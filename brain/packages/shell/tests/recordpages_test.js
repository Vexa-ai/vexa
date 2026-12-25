/* node brain/packages/shell/tests/recordpages_test.js · the whole page of a Person and of a Company, as People ships them, compiled now, fits the
 * Shell's contract and is drawn from one record's answers in a small DOM that refuses markup: the head and its facts, each section of
 * the main column, the aside, every link to the right record; and a record with a name alone draws no section with no rows. */
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const { LABELS } = require("./compiled.js");
const { check, draw } = require("../ui/compose.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const OPEN = path.resolve(__dirname, "../../../installer");
const out = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "d = from_disk(PACKAGES, SAMPLES)",
  "contract = json.loads(compile_package(d, 'shell')['contracts/composition.v1/components.json'])",
  "people = compile_package(d, 'people')",
  "types = {n: json.loads(people['types/%s.json' % n]) for n in ('Person', 'Company')}",
  "comps = {n: t['composition'] for n, t in types.items()}",
  "reads = {n: [k for p in t['projections'].values() for k in p['shape']] for n, t in types.items()}",
  "print(json.dumps({'contract': contract, 'comps': comps, 'reads': reads}))"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());

// a DOM with only what compose.js may use: no innerHTML, no markup
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = ""; this.on = {}; this.style = {}; this.hidden = false }
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "children", { get: function () { return this.childNodes.filter(function (c) { return c.tagName !== "#text" }) } });
Object.defineProperty(Node.prototype, "classList", { get: function () { var n = this; return { add: function (c) { if (n.className.split(" ").indexOf(c) < 0) n.className = (n.className + " " + c).trim() }, remove: function (c) { n.className = n.className.split(" ").filter(function (x) { return x !== c }).join(" ") }, contains: function (c) { return n.className.split(" ").indexOf(c) >= 0 }, toggle: function () {} } } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.removeAttribute = function (k) { if (this.attrs) delete this.attrs[k] };
Node.prototype.addEventListener = function (type, fn) { (this.on[type] = this.on[type] || []).push(fn) };
Node.prototype.removeEventListener = function () {};
Node.prototype.appendChild = function (c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.insertBefore = function (c, b) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; var i = this.childNodes.indexOf(b); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.focus = function () {};
Node.prototype.closest = function () { return null };
Node.prototype.querySelector = function (s) { return this.querySelectorAll(s)[0] || null };
Node.prototype.querySelectorAll = function (s) { var cs = s.split(",").map(function (x) { return x.trim() }), out = [];
  (function walk(n) { n.childNodes.forEach(function (c) { if (cs.some(function (q) { return q[0] === "." ? c.className.split(" ").indexOf(q.slice(1)) >= 0 : c.tagName === q })) out.push(c); walk(c) }) })(this); return out };
Node.prototype.all = function (cls) { return this.querySelectorAll("." + cls) };
const doc = { createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, createTextNode: function (t) { var n = new Node("#text"); n._text = String(t); return n },
  body: new Node("body"), addEventListener: function () {}, removeEventListener: function () {} };
const settle = function () { return new Promise(function (r) { setTimeout(r, 10) }) };

const ids = function (n) { return String(n).repeat(8) + "-1111-4111-8111-" + String(n).repeat(12) };
const ANA = ids(1), BEN = ids(2), CLEO = ids(3), LTD = ids(4), CALL = ids(5), TASK = ids(6), ARTICLE = ids(7), TRADE = ids(8), LAND = ids(9);
const AT = "2026-12-12T10:00:00Z";
function brainOf(rec, pv) {
  return { ask: function (call) { return Promise.resolve(call === "read" ? rec : call === "projection" ? [pv] : null) },
           href: function (k) { return "/?record=" + k }, flow: function () { return Promise.resolve(null) }, move: function () { return Promise.resolve() } };
}
// a read with no rows answers an empty list: each read of the page's Type has one unless the record says otherwise
async function page(name, rec, rows) {
  const pv = Object.assign(Object.fromEntries(out.reads[name].map(function (k) { return [k, []] })), rows);
  const comp = out.comps[name], bad = check(comp, out.contract);
  ok(name + ": its page fits the Shell's contract", bad.length === 0, bad.slice(0, 3));
  const r = await draw(doc, comp, out.contract, brainOf(rec, pv), rec.id);
  await settle();
  ok(name + ": its page draws", !!(r && r.el), r && r.refusals);
  if (!r || !r.el) throw new Error(name + " drew nothing");
  return r.el;
}
function shown(s) { for (let n = s; n; n = n.parentNode) if (n.hidden) return false; return true }
// two rules of shell.css take a section with no rows off the page: its lists all quiet, or its table empty with nothing to press
const CSS = fs.readFileSync(path.resolve(__dirname, "../ui/shell.css"), "utf8");
const RULES = ['.shell-section:has(> .shell-empty-quiet):not(:has(> :not(.shell-title):not(.shell-empty-quiet))) { display: none; }',
               '.shell-section:has(> .shell-table-box > p.shell-empty):not(:has(tbody tr, button, input, textarea, [role="switch"])) { display: none; }'];
const has = function (n, cls) { return n.className.split(" ").indexOf(cls) >= 0 };
function offByStyle(s) {
  const rest = s.children.filter(function (c) { return !has(c, "shell-title") });
  if (rest.length && rest.every(function (c) { return has(c, "shell-empty-quiet") })) return true;
  return rest.some(function (c) { return has(c, "shell-table-box") && c.children.some(function (x) { return x.tagName === "p" && has(x, "shell-empty") }) })
    && !s.querySelectorAll("button, input, textarea").length && !s.querySelectorAll("tbody").some(function (b) { return b.children.length > 0 });
}
const text = function (n) { return n ? n.textContent : "" };
const href = function (n) { return n && n.getAttribute("href") };
const one = function (e, cls) { return e.querySelectorAll("." + cls).filter(shown)[0] || null };
const titled = function (e, box, head, title) { return e.querySelectorAll("." + box).filter(function (s) { return shown(s) && text(s.querySelector("." + head)).indexOf(title) === 0 })[0] || null };
const section = function (e, title) { return titled(e, "shell-section", "shell-title", title) };
const aside = function (e, title) { return titled(e, "shell-aside", "shell-aside-label", title) };
const fact = function (e, label) { return e.querySelectorAll(".shell-fact").filter(function (f) { return text(f.querySelector(".shell-fact-label")) === label })[0] || null };
const linkTo = function (box, words, id) { return !!box && box.querySelectorAll("a").some(function (a) { return text(a).indexOf(words) >= 0 && href(a) === "/?record=" + id }) };
function holds(e, name, title, words) { const s = section(e, title); ok(name + ": “" + title + "” holds its rows", !!s && words.every(function (w) { return text(s).indexOf(w) >= 0 }), s ? text(s) : "no such section shown") }
function factIs(e, name, label, value, to) { const f = fact(e, label); ok(name + ": the fact " + label, !!f && value.test(text(f.querySelector(".shell-fact-value"))) && (!to || linkTo(f, "", to)), f && text(f)) }
const SECTIONS = ["Direct reports", "To check", "Next step", "What we know", "What they told you", "Gaps to close", "Leadership", "Industries", "Tags", "Open questions", "Timeline"];
const ASIDES = ["Also at", "People", "Wiki", "Linked from", "Calls"];

(async function () {
  // a Person with an answer for each part
  let e = await page("Person", { id: ANA, name: "Ana Example", fields: { title: "Head of examples", email: "ana@example.com", last_met: AT, last_met_call: CALL, meetings: "3" } }, {
    description: [{ text: "Ruth runs the example team." }],
    managers: [{ key: CLEO, name: "Cleo Example" }], reports: [{ key: BEN, to: BEN, name: "Ben Example" }], orgs: [{ key: LTD, name: "Example Ltd", sub: "example.com" }],
    residences: [{ key: LAND, name: "Exampleland" }],
    next_step: [{ text: "Send the example plan", source: "Weekly example call" }],
    acts: [{ name: "Check the example list", to: TASK, who: "Ana Example", src_to: CALL, ref: TASK }],
    met: [{ key: CALL, name: "Weekly example call", sub: AT }],
    to_check: [{ at: AT, why: "Two spellings of the name", call: "Weekly example call" }],
    learned: [{ who: AT, text: "Works on Mondays", source: "Weekly example call" }], group_notes: [{ who: AT, text: "Prefers short notes", source: "" }],
    told: [{ text: "The trial starts in May", source: "Weekly example call", at: AT }],
    open_items: [{ who: "question", text: "Which team is next?" }], timeline: [{ who: AT, text: "Joined the example trial" }],
    also: [{ key: LTD, name: "Example Ltd", people: [{ key: BEN, to: BEN, name: "Ben Example", sub: "Analyst" }] }],
    wiki: [{ key: ARTICLE, to: ARTICLE, name: "Example article" }],
    calls: [{ key: CALL, to: CALL, name: "Weekly example call", sub: AT }],
    source_rows: [{ name: "Example profile", href: "https://example.com/ana", kind: "page" }] });
  ok("Person: the head says the name and the title", text(one(e, "shell-page-title")) === "Ana Example" && text(one(e, "shell-head-sub")) === "Head of examples", text(one(e, "shell-head")));
  factIs(e, "Person", "Company", /^Example Ltd$/, LTD); factIs(e, "Person", "Reports to", /^Cleo Example$/, CLEO);
  factIs(e, "Person", "Email", /^ana@example\.com$/); factIs(e, "Person", "Last met", /12 Dec/, CALL); factIs(e, "Person", "Calls", /^3$/);
  ok("Person: Location is a field under the facts", e.querySelectorAll(".shell-field").some(function (f) { return text(f) === "LocationExampleland" }), e.querySelectorAll(".shell-field").map(text));
  ok("Person: what is known of them, as prose", text(one(e, "shell-rprose")).indexOf("Ruth runs the example team.") >= 0, text(one(e, "shell-rprose")));
  holds(e, "Person", "Direct reports", ["Ben Example"]);
  holds(e, "Person", "Next step", ["Send the example plan", "Weekly example call"]);
  holds(e, "Person", "To check", ["Two spellings of the name"]);
  holds(e, "Person", "What we know", ["Works on Mondays", "Prefers short notes"]);
  holds(e, "Person", "What they told you", ["The trial starts in May"]);
  holds(e, "Person", "Open questions", ["Which team is next?"]);
  holds(e, "Person", "Timeline", ["Joined the example trial"]);
  ok("Person: a report is a link to their record", linkTo(section(e, "Direct reports"), "Ben Example", BEN));
  ok("Person: an open action, its title a link to it", linkTo(one(e, "shell-acts"), "Check the example list", TASK), text(one(e, "shell-acts")));
  ok("Person: the last call, a link to it", linkTo(one(e, "shell-lastcall"), "Weekly example call", CALL), text(one(e, "shell-lastcall")));
  ok("Person: who else is at their company", linkTo(aside(e, "Also at"), "Ben Example", BEN) && text(aside(e, "Also at")).indexOf("Analyst") >= 0, text(aside(e, "Also at")));
  ok("Person: the articles about them", linkTo(aside(e, "Wiki"), "Example article", ARTICLE), text(aside(e, "Wiki")));
  ok("Person: every call they were in", linkTo(aside(e, "Calls"), "Weekly example call", CALL), text(aside(e, "Calls")));
  ok("Person: the private note says it is", text(one(e, "shell-note-label")) === LABELS.note_only, text(one(e, "shell-note")));
  const src = one(e, "shell-source-name");
  ok("Person: a source, a link to its page", text(src) === "Example profile" && href(src) === "https://example.com/ana", src && src.attrs);

  // a Company with an answer for each part
  e = await page("Company", { id: LTD, name: "Example Ltd", fields: { domain: "example.com", last_met: AT, meetings: "4" } }, {
    description: [{ text: "Example Ltd makes examples." }], workforce: [{ count: "1200", note: "" }],
    industries: [{ key: TRADE, to: TRADE, name: "Example trade" }], countries: [{ key: LAND, name: "Exampleland", region: [{ key: CLEO, name: "Example region" }] }],
    people: [{ key: ANA, to: ANA, name: "Ana Example", sub: "Head of examples" }, { key: BEN, to: BEN, name: "Ben Example", sub: "Analyst" }],
    leaders: [{ key: CLEO, to: CLEO, name: "Cleo Example", sub: "Director" }], tag_rows: [{ key: TASK, name: "Example tag" }],
    next_step: [{ text: "Plan the next example call", source: "Weekly example call" }],
    to_check: [{ at: AT, why: "Two domains", call: "Weekly example call" }],
    learned: [{ who: AT, text: "Has two offices", source: "Weekly example call" }], team_notes: [{ who: "Ana Example", at: AT, kept: [{ key: TASK, name: "Example team" }], text: "Ask for Leo first", source: "" }],
    told: [{ who: "Ana Example", text: "They hire in June", source: "Weekly example call", at: AT }],
    gaps: [{ who: AT, text: "Who signs is not known" }], open_items: [{ who: "question", text: "Which office is first?" }], timeline: [{ who: AT, text: "First example call" }],
    wiki: [{ key: ARTICLE, to: ARTICLE, name: "Example article" }],
    source_rows: [{ name: "Example site", href: "https://example.com/about", kind: "page" }] });
  ok("Company: the head says the name and the domain", text(one(e, "shell-page-title")) === "Example Ltd" && text(one(e, "shell-head-sub")) === "example.com", text(one(e, "shell-head")));
  factIs(e, "Company", "Industry", /^Example trade$/, TRADE); factIs(e, "Company", "Country", /^Exampleland$/, LAND); factIs(e, "Company", "Region", /^Example region$/, CLEO);
  factIs(e, "Company", "Headcount", /^1,200$/); factIs(e, "Company", "Last met", /12 Dec/); factIs(e, "Company", "Calls", /^4$/);
  ok("Company: what is known of it, as prose", text(one(e, "shell-rprose")).indexOf("Example Ltd makes examples.") >= 0, text(one(e, "shell-rprose")));
  holds(e, "Company", "To check", ["Two domains"]);
  holds(e, "Company", "Next step", ["Plan the next example call"]);
  holds(e, "Company", "What we know", ["Has two offices", "Ask for Leo first", "Example team", "Ana Example", "12 Dec"]);
  holds(e, "Company", "What they told you", ["They hire in June"]);
  holds(e, "Company", "Gaps to close", ["Who signs is not known"]);
  holds(e, "Company", "Leadership", ["Cleo Example"]);
  holds(e, "Company", "Industries", ["Example trade"]);
  holds(e, "Company", "Tags", ["Example tag"]);
  holds(e, "Company", "Open questions", ["Which office is first?"]);
  holds(e, "Company", "Timeline", ["First example call"]);
  ok("Company: its people in the aside, counted, each a link", text(one(aside(e, "People") || e, "shell-aside-label")).indexOf("2") > 0 && linkTo(aside(e, "People"), "Ana Example", ANA) && linkTo(aside(e, "People"), "Ben Example", BEN), text(aside(e, "People")));
  ok("Company: the articles about it", linkTo(aside(e, "Wiki"), "Example article", ARTICLE), text(aside(e, "Wiki")));

  // a name alone: the head and no section or list with no rows; no fact with no value
  ok("shell.css has the two rules that take a section with no rows off the page", RULES.every(function (r) { return CSS.indexOf(r) >= 0 }), RULES.filter(function (r) { return CSS.indexOf(r) < 0 }));
  for (const kind of ["Person", "Company"]) {
    e = await page(kind, { id: ANA, name: "Bare Example", fields: {} }, {});
    ok(kind + " with a name alone: the name is there", text(one(e, "shell-page-title")) === "Bare Example", text(one(e, "shell-page-title")));
    const drawn = SECTIONS.filter(function (t) { const s = section(e, t); return s && !offByStyle(s) }).concat(ASIDES.filter(function (t) { return aside(e, t) }));
    ok(kind + " with a name alone: no section with no rows is shown", drawn.length === 0, drawn);
    ok(kind + " with a name alone: no fact with no value", e.querySelectorAll(".shell-fact").length === 0, e.querySelectorAll(".shell-fact").map(text));
  }
  console.log(failed ? "recordpages FAILED " + failed : "recordpages all passed"); process.exit(failed ? 1 : 0);
})().catch(function (err) { console.log("FAIL", err); process.exit(1) });
