/* node brain/packages/shell/tests/wiki_test.js · an article's body: sections as prose, Contents over
 * them, References with r<n> anchors and source chips, the hatnote's look, and the History table naming a section by its id */
const path = require("path");
const fs = require("fs");
const { execFileSync } = require("child_process");
const { WORDS } = require("./compiled.js");
const shell = require("../ui/compose.js"), { check, draw } = shell;

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const OPEN = path.resolve(__dirname, "../../../installer");
const CONTRACT = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)",
  "c = compile_package(S, 'shell')['contracts/composition.v1/components.json']", "print(c.decode() if isinstance(c, bytes) else c)"].join("\n")], { cwd: OPEN }));

// a DOM with only what compose.js may use: no markup; text as #text children, as a browser has them
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = ""; this.nodeType = tag === "#text" ? 3 : 1 }
Object.defineProperty(Node.prototype, "children", { get: function () { return this.childNodes } });
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = ""; this.appendChild(doc.createTextNode(v)) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.removeAttribute = function (k) { if (this.attrs) delete this.attrs[k] };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.addEventListener = function (type, fn) { (this.on = this.on || {})[type] = fn };
Node.prototype.appendChild = function (c) { var kids = c.tagName === "#frag" ? c.childNodes.slice() : [c], self = this; kids.forEach(function (k) { k.parentNode = self; self.childNodes.push(k) }); return c };
Node.prototype.insertBefore = function (c, ref) { c.parentNode = this; var i = this.childNodes.indexOf(ref); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.replaceChild = function (n, old) { var i = this.childNodes.indexOf(old), kids = n.tagName === "#frag" ? n.childNodes.slice() : [n];
  kids.forEach(function (k) { k.parentNode = this }, this); this.childNodes.splice.apply(this.childNodes, [i, 1].concat(kids)); old.parentNode = null; return old };
Node.prototype.all = function (sel) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === sel || c.className.split(" ").indexOf(sel) >= 0) out.push(c); walk(c) }) })(this); return out };
Node.prototype.querySelectorAll = function (sel) { var self = this; return sel.split(",").map(function (t) { return t.trim() }).reduce(function (a, t) { return a.concat(self.all(t)) }, []) };
Node.prototype.querySelector = function () { return null };
const doc = { createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"), activeElement: null,
  createTextNode: function (v) { const n = new Node("#text"); n._text = String(v); n.nodeValue = String(v); return n },
  createDocumentFragment: function () { return new Node("#frag") }, addEventListener: function () {}, removeEventListener: function () {} };

const KEY = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa", S1 = "11111111-1111-4111-8111-111111111111", S2 = "22222222-2222-4222-8222-222222222222",
  S3 = "33333333-3333-4333-8333-333333333333", S4 = "44444444-4444-4444-8444-444444444444", GONE = "99999999-9999-4999-8999-999999999999";
const brain = { ask: async function () { return null }, href: function (k) { return "/?o=" + k } };
const page = function (kids) { return { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Northgate Data", look: "article" }, kids: kids } } };
const S = WORDS.sentences;

(async function () {
  // the sections, as the Wiki's projection gives them: out of order (as their links were added), order a string
  const SECTIONS = [
    { key: S3, anchor: S3, title: "The planting plan", text: "The plan names the new beds.[5]", order: "30", depth: "1" },
    { key: S1, anchor: S1, title: "Joining", text: "Northgate Data took the greenhouse in on 9 March.[1] It joins [[Labs]].", order: "10", depth: "1" },
    { key: S4, anchor: S4, title: "Our beds", text: "Two of our beds are not on the plan.", order: "35", depth: "2" },
    { key: S2, anchor: S2, title: "The name", text: "The gardeners asked for a new name.\n\nA second paragraph.", order: "20", depth: "" }];
  const CITES = [{ n: "1", kind_: "call", title: "Gardeners call", src: S1, at: "90", words: "we take it in" },
    { n: "5", kind_: "doc", title: "Planting plan, draft 2", href: "https://example.org/plan" },
    { n: "2", kind_: "email", title: "Name change" }, { n: "3", kind_: "record", title: "Larkfield renewal", src: S2, state: "holds" },
    { n: "4", kind_: "read", title: "Seed accounts", state: "one statement no longer holds", stale: "on" }];

  // Text's cites take the fields a [n] needs: url (https), src and at
  const TCITES = CITES.map(function (c) { var o = { n: c.n, title: c.title }; if (c.href) o.url = c.href; if (c.src) o.src = c.src; if (c.at) o.at = c.at; return o });
  // 1. Sections as article prose
  const BODY = page([{ c: "text", p: { items: SECTIONS, order_by: "order", cite: "on", cites: TCITES, create: "Article" } }]);
  ok("body: text with items and order_by passes the check", check(BODY, CONTRACT).length === 0, check(BODY, CONTRACT));
  ok("body: text with neither value nor items still draws (value no longer required)", check(page([{ c: "text", p: {} }]), CONTRACT).length === 0, check(page([{ c: "text", p: {} }]), CONTRACT));
  const eb = (await draw(doc, BODY, CONTRACT, brain, KEY)).el, body = eb.all("shell-article-body")[0];
  ok("body: one prose body, no cards", !!body && eb.all("shell-xturns").length === 0 && eb.all("shell-thread").length === 0);
  const heads = body.all("shell-article-head").map(function (h) { return h.tagName + ":" + h.textContent + "#" + h.id });
  ok("body: a heading a section, in order (10, 20, 30, 35), h2 or h3 by depth, each with its anchor",
     heads.join("|") === ["h2:Joining#shell-s-" + S1, "h2:The name#shell-s-" + S2, "h2:The planting plan#shell-s-" + S3, "h3:Our beds#shell-s-" + S4].join("|"), heads);
  ok("body: each section's text is paragraphs under its heading", body.childNodes[1].className.indexOf("shell-text-long") >= 0 && body.childNodes[3].all("p").length === 2
     && body.childNodes[1].all("p")[0].textContent.indexOf("Northgate Data took") === 0, body.childNodes.map(function (c) { return c.tagName + "." + c.className }));
  const sups = body.all("shell-cite").map(function (s) { return s.childNodes[0].getAttribute("href") });
  ok("body: [n] in a section links its source as the lead's does, else its line in References (#r<n>)", sups.join("|") === "/?o=" + S1 + "&at=90|https://example.org/plan", sups);
  ok("body: a [[Title]] in a section is a red link that makes an Article", body.all("shell-wl-red").length === 1 && body.all("shell-wl-red")[0].textContent === "Labs");
  const eo = (await draw(doc, page([{ c: "text", p: { items: SECTIONS } }]), CONTRACT, brain, KEY)).el;
  ok("body: with no order_by the rows keep the order they come in", eo.all("shell-article-head").map(function (h) { return h.textContent }).join("|") === "The planting plan|Joining|Our beds|The name");
  const ee = (await draw(doc, page([{ c: "text", p: { items: [], empty: "No sections yet" } }]), CONTRACT, brain, KEY)).el;
  ok("body: none says its empty words", ee.all("shell-empty").length === 1 && ee.all("shell-empty")[0].textContent === "No sections yet");

  // 2. Contents over the same rows
  const CT = page([{ c: "contents", p: { items: SECTIONS, order_by: "order", number: "on", tail: "References=refs" } },
    { c: "text", p: { items: SECTIONS, order_by: "order" } }, { c: "section", p: { title: "References", id: "refs" }, kids: [{ c: "citations", p: { items: CITES } }] }]);
  ok("contents: number, order_by and tail pass the check", check(CT, CONTRACT).length === 0, check(CT, CONTRACT));
  const ec = (await draw(doc, CT, CONTRACT, brain, KEY)).el, box = ec.all("shell-contents")[0], items = box.all("shell-contents-item");
  const said = items.map(function (a) { return a.all("shell-contents-n")[0].textContent + " " + a.all("shell-contents-text")[0].textContent + "@" + a.getAttribute("href") });
  ok("contents: numbered 1, 2, 3, 3.1, 4 in order, each to its section's anchor, References last",
     said.join("|") === ["1 Joining@#shell-s-" + S1, "2 The name@#shell-s-" + S2, "3 The planting plan@#shell-s-" + S3, "3.1 Our beds@#shell-s-" + S4, "4 References@#shell-s-refs"].join("|"), said);
  ok("contents: a subsection nests under its section", box.all("ol").length === 2 && box.all("ol")[1].parentNode.textContent.indexOf("The planting plan") >= 0);
  const ids = {}; (function walk(n) { n.childNodes.forEach(function (c) { if (c.id) ids[c.id] = 1; walk(c) }) })(ec);
  ok("contents: every link lands on an id on the page", items.every(function (a) { return ids[a.getAttribute("href").slice(1)] }), Object.keys(ids));
  const ep = (await draw(doc, page([{ c: "contents", p: { items: [{ n: "A", title: "Given", anchor: "x" }], number: "on" } }]), CONTRACT, brain, KEY)).el;
  ok("contents: a number a row gives is kept", ep.all("shell-contents-n")[0].textContent === "A");
  const ex = (await draw(doc, page([{ c: "contents", p: { items: [], tail: "References=refs" } }]), CONTRACT, brain, KEY)).el;
  ok("contents: no sections, no box (the tail alone is not drawn)", ex.all("shell-contents").length === 0);

  // 3. References
  const ef = (await draw(doc, page([{ c: "citations", p: { items: CITES } }]), CONTRACT, brain, KEY)).el, li = ef.all("shell-citation");
  ok("references: each line's anchor is r<n>", li.map(function (l) { return l.id }).join() === "r1,r5,r2,r3,r4", li.map(function (l) { return l.id }));
  ok("references: a source chip in the Shell's words: Call, Doc, Email, Record, Read",
     ef.all("shell-citation-kind").map(function (k) { return k.textContent }).join() === [S.cite_call, S.cite_doc, S.cite_email, S.cite_record, S.cite_read].join() && S.cite_read === "Read",
     ef.all("shell-citation-kind").map(function (k) { return k.textContent }));
  const lk = ef.all("shell-citation-title").map(function (t) { return String(t.getAttribute("href")) });
  ok("references: its link: the call at its second, https as given, a record by id, none when it has none", lk.join("|") === "/?o=" + S1 + "&at=90|https://example.org/plan|null|/?o=" + S2 + "|null", lk);
  { global.shellWords = global.shellWords || require("../ui/words.js").shellWords; const r = require("../ui/host.js").route(lk[0].slice(1));
    ok("references: the call's link opens that call at that second, as the address is read", !!r && r.record === S1 && r.at === 90, r) }
  ok("references: whether it still holds, a changed one marked", ef.all("shell-citation-state").map(function (x) { return x.textContent }).join("|") === "holds|one statement no longer holds"
     && li[4].className.indexOf("shell-citation-stale") >= 0 && li[3].className.indexOf("shell-citation-stale") < 0);
  const ec3 = (await draw(doc, page([{ c: "text", p: { value: "A claim long enough to need its source here, cited [2].", cite: "on", cites: [{ n: "2", title: "Name change" }] } }]), CONTRACT, brain, KEY)).el;
  ok("references: a [n] with no page of its own jumps to #r<n>", ec3.all("shell-cite")[0].childNodes[0].getAttribute("href") === "#r2");

  // 4. The hatnote
  const HN = page([{ c: "text", p: { value: "For our greenhouse inside it, see [[Sample Greenhouse|" + S1 + "]].", look: "note" } }]);
  ok("hatnote: text look note passes the check, another look does not", check(HN, CONTRACT).length === 0 && check(page([{ c: "text", p: { value: "x", look: "loud" } }]), CONTRACT).length > 0, check(HN, CONTRACT));
  const eh = (await draw(doc, HN, CONTRACT, brain, KEY)).el, hn = eh.all("shell-text-note")[0];
  ok("hatnote: marked as a note, its link a link", !!hn && hn.all("shell-wl")[0].getAttribute("href") === "/?o=" + S1);
  const CSS = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8"), rule = (/\.shell-text-long\.shell-text-note \{([^}]*)\}/.exec(CSS) || [])[1] || "";
  ok("hatnote: italic, muted and set in", /font-style: italic/.test(rule) && /color: var\(--text-2\)/.test(rule) && /padding-left: 20px/.test(rule), rule);
  ok("body: the CSS draws the article's heads", /\.shell-article-body > h2\.shell-article-head \{[^}]*border-bottom/.test(CSS) && /\.shell-article-body > h3\.shell-article-head/.test(CSS));

  // 5. History: a section edit names the section by its id only
  const HIST = [{ who: "2026-12-11T10:00:00Z", text: "Added the date", source: "", what: S1, part: "" },
    { who: "2026-12-10T09:00:00Z", text: "Dropped a part", source: "Shell", what: GONE, part: "" },
    { who: "2026-12-09T09:00:00Z", text: "Tightened the lead", source: "", what: "lead", part: "Lead" },
    { who: "2026-12-08T09:00:00Z", text: "Wrote it", source: "", what: "", part: "" }];
  const HT = page([{ c: "thread", p: { items: HIST, look: "table", parts: SECTIONS.map(function (s) { return { key: s.key, title: s.title } }), heads: "When|Who|Section|Why", whole: "Whole article", sources: "Shell=You|=Agent" } }]);
  ok("history: thread look table with parts, heads and whole passes the check", check(HT, CONTRACT).length === 0, check(HT, CONTRACT));
  const et = (await draw(doc, HT, CONTRACT, brain, KEY)).el;
  ok("history: a table with the package's heads", et.all("th").map(function (h) { return h.textContent }).join("|") === "When|Who|Section|Why");
  const pts = et.all("shell-changes-part").map(function (c) { return c.textContent });
  ok("history: a section edit says the section's heading, looked up by its id", pts[0] === "Joining", pts);
  ok("history: a removed section says so, never a blank", pts[1] === S.part_gone && S.part_gone === "a removed section" && et.all("shell-changes-gone").length === 1, pts);
  ok("history: a part the row names, and the whole article", pts[2] === "Lead" && pts[3] === "Whole article", pts);
  ok("history: who in the page's words, and why", et.all("shell-changes-who").map(function (c) { return c.textContent }).join() === "Agent,You,Agent,Agent"
     && et.all("shell-changes-why")[0].textContent === "Added the date");
  ok("history: when, a day and a time", et.all("shell-changes-when").every(function (c) { return c.getAttribute("data-at") && c.textContent.length > 4 }), et.all("shell-changes-when").map(function (c) { return c.textContent }));

  // a page's own parts drawn as a thread of cards (ui.thread(items=view.sections, look="cards")) read as the page's body:
  // in their declared order, the order Contents lists; each an h2 its Contents links to; its
  // markdown drawn (a list is a list); never cards
  { const LIST = [{ anchor: S1, title: "What we grow", text: "- Seeds sown\n- Beds planted\n- **Harvests**" }, { anchor: S2, title: "Open question", text: "Which bed first?" }];
    const TC = page([{ c: "contents", p: { items: LIST } }, { c: "section", p: { title: "", look: "bare" }, kids: [{ c: "thread", p: { items: LIST, look: "cards", empty: "No sections yet" } }] }]);
    ok("(the page passes the check)", check(TC, CONTRACT).length === 0, check(TC, CONTRACT));
    const et = (await draw(doc, TC, CONTRACT, brain, KEY)).el;
    const heads = et.all("shell-article-head"), links = et.all("shell-contents-item").map(function (a) { return a.getAttribute("href") });
    ok("parts as a thread of cards: the article's body, h2 each, in the declared order", heads.map(function (h) { return h.tagName + ":" + h.textContent }).join() === "h2:What we grow,h2:Open question" && et.all("shell-thread").length === 0, heads.map(function (h) { return h.textContent }));
    ok("Contents links to each heading", heads.every(function (h, i) { return links[i] === "#" + h.id }), [links, heads.map(function (h) { return h.id })]);
    ok("its markdown drawn: the list is a list, bold is bold", et.all("li").filter(function (l) { return !l.all("shell-contents-item").length }).length >= 3 && et.all("strong").some(function (b) { return b.textContent === "Harvests" }), null);
    const er = (await draw(doc, page([{ c: "thread", p: { items: [{ who: "2026-12-14T10:00:00Z", text: "A talk line" }], look: "cards" } }]), CONTRACT, brain, KEY)).el;
    ok("a thread of turns (no anchors) is still a thread", er.all("shell-article-body").length === 0, null);
    const et2 = (await draw(doc, page([{ c: "text", p: { value: "" } }, { c: "text", p: { value: "The lead." } }]), CONTRACT, brain, KEY)).el;
    ok("an empty Text draws nothing: no “—” over the lead", et2.all("shell-missing").length === 0 && et2.all("shell-empty").every(function (x) { return x.hidden === true }), null);
    const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
    ok("an uncited paragraph: a margin mark, never the whole paragraph underlined", /\.shell-uncited \{ text-decoration: none; border-left: 2px dotted/.test(css), null);
    ok("Contents: a block of the page's width, its parts in columns", /\.shell-contents \{ display: block; width: 100%; \}/.test(css) && /\.shell-contents > \.shell-contents-list \{ columns: 2 220px/.test(css), null); }
  console.log("wiki " + (failed ? "FAILED " + failed : "all passed"));
  process.exit(failed ? 1 : 0);
})();
