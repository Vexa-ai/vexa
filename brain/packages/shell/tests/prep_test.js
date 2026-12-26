/* node brain/packages/shell/tests/prep_test.js · a planned call's Prep tab: who the call is with, the company and what is known of it.
 * Calls' own Meeting page, compiled now, drawn in a small DOM that refuses markup. All people, companies and figures are invented. */
"use strict";
const path = require("path"), { execFileSync } = require("child_process");
require("./compiled.js");
const { check, draw } = require("../ui/compose.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const C = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)", "calls = compile_package(S, 'calls')",
  "page = [json.loads(v)['composition'] for k, v in calls.items() if k == 'types/Meeting.json'][0]",
  "view = json.dumps(json.loads(calls['types/Meeting.json'])['projections'])", "contract = json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])",
  "co = json.loads(compile_package(S, 'people')['types/Company.json'])['composition']", "print(json.dumps({'company': co, 'page': page, 'contract': contract, 'view': view}))"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
// the Prep tab alone, with its reads answered by hand: what it draws from what is linked
const prep = (function f(k) { if (!k || typeof k !== "object") return null; if (k.c === "tab" && k.p.label === "Prep") return k; for (const x of k.kids || []) { const y = f(x); if (y) return y } return null })(C.page.page);
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = ""; this.attrs = {}; this.style = {} }
Node.prototype = {
  appendChild(c) { this.childNodes.push(c); c.parentNode = this; return c }, insertBefore(c, b) { const i = b ? this.childNodes.indexOf(b) : -1; if (i < 0) this.childNodes.push(c); else this.childNodes.splice(i, 0, c); c.parentNode = this; return c },
  removeChild(c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); return c }, remove() { if (this.parentNode) this.parentNode.removeChild(this) },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  addEventListener() {}, contains() { return false }, focus() {},
  get firstChild() { return this.childNodes[0] || null }, get lastChild() { return this.childNodes[this.childNodes.length - 1] || null }, get children() { return this.childNodes },
  get textContent() { return this.hidden ? "" : this._text + this.childNodes.map((c) => c.textContent).join(" ") }, set textContent(v) { this._text = String(v); this.childNodes = [] },
  set innerHTML(v) { throw new Error("markup") },
  walk(f, out) { out = out || []; this.childNodes.forEach((c) => { if (f(c)) out.push(c); if (c.walk) c.walk(f, out) }); return out },
  matches1(s) { return s.split(",").some((x) => { x = x.trim(); return x[0] === "." ? (" " + this.className + " ").indexOf(" " + x.slice(1) + " ") >= 0 : this.tagName === x }) },
  querySelector(s) { return this.walk((c) => c.matches1 && c.matches1(s))[0] || null }, querySelectorAll(s) { return this.walk((c) => c.matches1 && c.matches1(s)) } };
const doc = { createElement: (t) => new Node(t), createElementNS: (n, t) => new Node(t), createTextNode: (t) => { const n = new Node("#text"); n._text = t; return n }, defaultView: null, addEventListener() {} };
const M = "aaaaaaaa-0000-4000-8000-000000000001", P = (n) => "bbbbbbbb-0000-4000-8000-00000000000" + n, CO = "cccccccc-0000-4000-8000-000000000001";
// the page reads the Meeting (it) and its view (pv), whose rows are given here in the shape the compiled projection picks
async function page(it, rows) {
  const reads = { it: C.page.reads.it, pv: C.page.reads.pv }, comp = { v: "composition.v1", reads, page: { c: "frame", p: { title: "Call", solo: "on" }, kids: [{ c: "tabs", p: { id: "meeting" }, kids: [prep] }] } };
  const brain = { ask: async (call) => call === "read" ? it : [Object.assign({ people: [], companies: [], brief: [], plan: [] }, rows)], href: (k) => "?o=" + k };
  return (await draw(doc, comp, C.contract, brain, M)).el;
}
const PEOPLE = [{ key: P(1), name: "Ana Example", sub: "Founder & CEO, Example Ltd", line: "Decides for Example Ltd.", email: "ana@example.com", link: "https://example.com/people/ana" },
                { key: P(2), name: "Ben Sample", sub: "Gardener", line: "Builds it.", email: "javascript:alert(1)", link: "javascript:alert(1)" }];
const FIRM = { key: CO, name: "Example Ltd", sub: "example.com", line: "Small invented company that grows seed packets.", needs: [{ name: "Grow seed packets" }], industry: [{ name: "Gardening" }], sites: [{ url: "https://example.com" }], leadership: [{ key: P(3), name: "Kim Sample", sub: "CTO" }], team: [] };
const body = (b) => { const o = Object.assign({ kind: "Meeting", status: "scheduled", title: "Call" }, b); return Object.assign({ body: o, name: "Call", fields: o }, o) };
(async function () {
  {   // the Call tab of a planned call: what is drawn, hidden parts left out
    const tabOf = (name) => (function f(k) { if (!k || typeof k !== "object") return null; if (k.c === "tab" && k.p.label === name) return k; for (const x of k.kids || []) { const y = f(x); if (y) return y } return null })(C.page.page);
    const seen = (e) => e.hidden || /shell-folded/.test(e.className) ? (e.childNodes[0] && !e.hidden ? e.childNodes[0].textContent : "") : e._text + e.childNodes.map(seen).join(" ");
    const boxes = (e) => e.walk((c) => c.tagName === "input" && (function up(x) { return !x || (!x.hidden && !/shell-folded/.test(x.className) && up(x.parentNode)) })(c)).length;
    const call = async (b) => { const kids = b.status ? tabOf("Call").kids.slice(0, 2) : prep.kids, comp = { v: "composition.v1", reads: { it: C.page.reads.it, pv: C.page.reads.pv }, page: { c: "frame", p: { title: "Call", solo: "on" }, kids } };
      return (await draw(doc, comp, C.contract, { ask: async (c) => c === "read" ? body(b) : [{ words: [], companies: [], brief: [] }], href: (k) => "?o=" + k }, M)).el };
    const soon = new Date(Date.now() + 864e5).toISOString();
    let e = await call({ started_at: soon, source: "calendar", calendar_event: "x", bots_join: "calendar" });
    ok("a calendar call: the box for another link is one line, folded", /Use a different meeting link/.test(seen(e)) && boxes(e) === 0 && e.walk((c) => c.tagName === "input").length === 1, seen(e));
    e = await call({ started_at: soon });
    ok("no calendar: the same line, folded", /Use a different meeting link/.test(seen(e)) && boxes(e) === 0, seen(e));
    const bad = check(require("../ui/host.js").noDrawers(C.page), C.contract);
    ok("in the side panel, the page is still sound", !bad.length, bad);
    const flat = JSON.stringify(require("../ui/host.js").noDrawers(C.page).page);
    ok("in the side panel, no drawer nor what opens one", JSON.stringify(C.page.page).includes('"drawer"') && !flat.includes('"drawer"') && !flat.includes('"opens":"words"') && flat.includes('"Actions"'), flat.length);
    e = await call({ status: "failed", calendar_event: "x", source: "calendar" });
    ok("its join failed: the box, open", boxes(e) === 1, seen(e));
  }
  ok("the Meeting page is sound by the Shell's contract", !check(C.page, C.contract).length, check(C.page, C.contract));
  ok("the view picks every field a card draws", ["name", "email", "needs", "industry", "sites", "leadership", "job", "headcount", "funding", "company", "agenda", "goal"].every((k) => C.view.indexOf('"' + k + '"') >= 0 || C.view.indexOf("/" + k + '"') >= 0), C.view.slice(0, 600));
  for (const pr of [undefined, "asked", "ready"]) {
    const el = await page(body({ prep: pr }), { people: PEOPLE, companies: [FIRM] }), t = el.textContent, W = " (prep " + pr + ")";
    ok("the company comes first, then who you're talking to" + W, /^[^]*?Company[^]*Example Ltd[^]*Who you're talking to[^]*Ana Example/.test(t) && ["Ask your agent to prep", "Being written", "private to the account"].every((x) => t.indexOf(x) < 0 || t.indexOf(x) > t.indexOf("Headcount")), t.slice(0, 300));
    ok("each person: name, title, who they are" + W, ["Ana Example", "Founder & CEO, Example Ltd", "Decides for Example Ltd."].every((x) => t.indexOf(x) >= 0), t);
    ok("the company: its summary, then each line there is" + W, ["Small invented company", "Job to be done", "Grow seed", "Industry", "Gardening", "Website", "Leadership", "Kim Sample", "CTO"].every((x) => t.indexOf(x) >= 0) && t.indexOf("Small invented company") < t.indexOf("Job to be done"), t);
    ok("a line with nothing is not drawn" + W, t.indexOf("Funding") < 0 && t.indexOf("Also") < 0, t);
    ok("no invite list once people are linked" + W, t.indexOf("Invited") < 0, t);
    ok("the brief written elsewhere is said only when ready" + W, (t.indexOf("private to the account") >= 0) === (pr === "ready"), t);
    const as = el.walk((c) => c.tagName === "a").map((a) => a.getAttribute("href"));
    ok("names open their pages, the site is a link, no email" + W, ["?o=" + P(1), "?o=" + CO, "https://example.com"].every((h) => as.indexOf(h) >= 0) && !as.some((h) => /^mailto:/.test(h)), as);
    ok("no other scheme is ever a link" + W, !as.some((h) => /^javascript/i.test(h)), as);
  }
  let t = (await page(body({ prep: "ready" }), { people: PEOPLE, companies: [FIRM, Object.assign({}, FIRM, { key: CO.replace("1", "2"), name: "Larkfield", needs: [{ name: "Second job" }] })], brief: [{ key: "b", agenda: ["One — two"], watch_out: [], questions: [] }] })).textContent;
  ok("a second company's lines come under its name", t.indexOf("Also") >= 0 && t.indexOf("Also") < t.indexOf("Second job"), t);
  ok("a brief this sign-in can read: its agenda, and no word of another account", t.indexOf("private to the account") < 0 && t.indexOf("One") >= 0, t);
  const tips = (await page(body({}), { people: [Object.assign({}, PEOPLE[0], { badges: ["power: Decides", "Ex-COO", "past: Sample GmbH"] }), PEOPLE[1]] })).querySelectorAll(".shell-ref-tip");
  ok("the hover holds exactly the badges, their first word hidden", tips[0].textContent.trim() === "Decides Ex-COO Sample GmbH" && tips[0]._text === "" && tips[0].childNodes.map((x) => x.className).join("|") === "shell-mini shell-mini-power|shell-mini|shell-mini shell-mini-past", tips[0].textContent);
  ok("with no badges, the line", tips[1].textContent === "Builds it." && tips[1].tagName === "p", tips[1].textContent);
  t = (await page(body({ attendees: ["Ruth", "Tom"] }), {})).textContent;
  ok("nobody linked, no company: no company part", t.indexOf("Ruth") < 0 && t.indexOf("Job to be done") < 0 && !/\bCompany\b/.test(t), t);
  t = (await page(body({}), {})).textContent;
  ok("nobody known: neither part", t.indexOf("Who you're talking to") < 0, t);
  t = (await page(body({ status: "completed" }), { people: PEOPLE, companies: [FIRM] })).textContent;
  ok("a call that is over: a company that came up in it is no card", t.indexOf("Job to be done") < 0 && t.indexOf("Ana Example") >= 0, t);
  // the rows read as the page reads them: Calls' own recipe, through host.js, from the linked records
  const host = require("../ui/host.js"), end = (kind, id, b) => ({ kind, dir: "in", node: { id, body: JSON.stringify(b) } });
  const hb = host.makeBrain((u) => u.startsWith("/v1/node/" + M) ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ id: M, body: { kind: "Meeting" }, facts: [], links: [
    end(105, P(1), { kind: "Person", name: "Ana Example" }),
    end(103, CO, { kind: "Company", name: "Example Ltd" }),
    end(103, CO.replace("1", "2"), { kind: "Company", name: "Odd" }),
    end(103, P(7), { kind: "Brief", agenda: ["One — two"], watch_out: ["know: three"], questions: [], leadership: ["Ana Example — CEO", "Priya — CTO"], people: [{ a: 1 }], headcount: "20" })] }) }) : Promise.reject(new Error(u)), () => {});
  Object.assign(hb.projections, JSON.parse(C.view));
  const row = (await hb.ask("projection", { name: "meeting_view", params: { key: M } }))[0];
  ok("a linked record's list comes as the list it is", JSON.stringify(row.brief[0].leadership) === '["Ana Example — CEO","Priya — CTO"]' && JSON.stringify(row.brief[0].agenda) === '["One — two"]' && row.brief[0].watch_out.length === 1, row);
  ok("a list of records or an empty list gives nothing, text picks stay text", !("people" in row.brief[0]) && !("questions" in row.brief[0]) && row.brief[0].headcount === "20", row);
  t = (await page(body({ prep: "ready" }), row)).textContent;
  ok("the page draws them: leadership (each name, then its role), and the brief's agenda", ["Leadership", "Ana Example", "CEO", "Priya", "CTO", "One"].every((x) => t.indexOf(x) >= 0) && t.indexOf("private to the account") < 0, t);
  // a picture the app keeps (keep_picture) is drawn from its own address; any other path never is
  const imgs = async (u) => (await page(body({ prep: "ready" }), Object.assign({}, row, { people: [{ key: P(1), name: "Ana Example", img: u }] }))).querySelectorAll("img").map((x) => x.src || x.getAttribute("src"));
  ok("a kept picture is drawn", (await imgs("/v1/bytes/" + P(1))).indexOf("/v1/bytes/" + P(1)) >= 0, await imgs("/v1/bytes/" + P(1)));
  for (const bad of ["/v1/bytes/../node/" + P(1), "/v1/erase", "javascript:alert(1)", "data:image/svg+xml,x", "//evil.example/a.png"]) ok("not drawn: " + bad, (await imgs(bad)).length === 0, 0);
  // a brief says who the call is with, whether or not the company and people are linked
  const bf = Object.assign({}, row, { companies: [], people: [], brief: [{ key: P(7), agenda: ["One"], company: "Larkfield", job: "Plan the beds", industry: "Orchards", headcount: "1234", headcount_note: "invented", leadership: ["Ruth — CEO"], people: ["Leo — CTO"] }] });
  t = (await page(body({ prep: "ready" }), bf)).textContent;
  ok("the brief's company and people are drawn with nothing linked", ["Larkfield", "Plan the beds", "1,234", "Ruth", "CEO", "Leo"].every((x) => t.indexOf(x) >= 0), t);
  // a list drawn as the host makes it: a column with no refs still passes, one with refs links, rows open the side panel
  const lp = require("../ui/host.js").listPage("People", [{ key: P(1), kind: "Person", name: "Ruth", company: "Larkfield" }],
    { sort: "name", columns: [{ key: "name", label: "Person", as: "ref", refs: undefined, href: "?t=Person" }, { key: "company", label: "Company", as: "text", refs: "Company", href: "?t=Person" }] }, null, "x", { fields: ["title"] });
  ok("the host's list passes", check(lp, C.contract).length === 0, check(lp, C.contract));
  ok("its rows open beside it", lp.page.kids[0].p.peek === "on", lp.page.kids);
  const lt = (await draw(doc, lp, C.contract, { ask: async () => [], href: (k) => "?o=" + k, named: async (k, n) => k === "Company" && n === "Larkfield" ? CO : null })).el;
  await new Promise((r) => setTimeout(r, 20));
  ok("a company named in a row is a link to it", lt.querySelectorAll(".shell-cell-link").map((x) => x.textContent + x.getAttribute("href")).join() === "Larkfield?o=" + CO, lt.textContent);
  // the Company page: its facts under the name, then the next step, what they told you, the gaps
  const cb = Object.assign({ kind: "Company" }, FIRM), cr = (await draw(doc, C.company, C.contract, { ask: async (call) => call === "read" ? { body: cb, name: cb.name, fields: cb } : [{ industries: [{ key: P(4), name: "Gardening" }], workforce: [{ count: "20" }], people: [{ key: P(1), name: "Ana Example", sub: "CEO" }], told: [{ who: "Ruth", text: "We need it", act: "asked" }], gaps: [{ text: "Who signs", who: "2026-12-01" }], next_step: [{ text: "Call again" }], user_job: [{ key: P(9), name: "Seed orders" }] }], href: (k) => "?o=" + k }, CO)).el;
  const ct = cr.textContent, at = ["Example Ltd", "Industry", "Headcount", "Job to be done", "What they told you", "Gaps to close"].map((x) => ct.indexOf(x));
  ok("the Company page: its head, its Facts box, what they told you, gaps, in that order (its People in the aside)", at.every((x, i) => x >= 0 && (!i || x > at[i - 1])) && cr.querySelector(".shell-rail") && /People/.test(cr.querySelector(".shell-rail").textContent), at);
  ok("the Company page: no Company · Deal · Activity block", !cr.querySelectorAll(".shell-title").some((x) => /^(Company|Deal|Activity)$/.test(x.textContent)), 0);
  ok("a fact it does not have is not drawn", ct.indexOf("Funding") < 0, ct);
  process.exit(failed ? 1 : 0);
})();
