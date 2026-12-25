/* node brain/packages/shell/tests/homedraw_test.js · a box a package adds to the home page, as the Shell draws it (overview.js):
 *   what it asks the brain as the person looking, its number with its label or a count with “+”, its stage presses in the
 *   package's own order and the find each press sends, its rows and their right-hand values, a box with nothing in sight left
 *   out, the Shell's own boxes left out only when the installed kinds are known, and a list's bar. Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const fs = require("fs"), path = require("path");
const shellOverview = new Function(fs.readFileSync(path.join(__dirname, "../ui/overview.js"), "utf8") + "\nreturn shellOverview;")();

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const W = Object.assign({}, shellWords().LABELS, shellWords().SENTENCES);

// ── a small DOM: elements, text, and the selectors the overview uses (tag, .class, [attr], a b, a > b, a, b) ───────────────
function El(tag, doc) {
  this.tagName = tag.toUpperCase(); this.ownerDocument = doc; this.childNodes = []; this.parentElement = null; this._text = "";
  this.attrs = {}; this.dataset = {}; this.style = { setProperty() {} }; this.hidden = false; this.on = {};
  const el = this;
  this.classList = {
    add: (...c) => { const s = new Set(el.className.split(" ").filter(Boolean)); c.forEach(x => s.add(x)); el.className = [...s].join(" ") },
    remove: (...c) => { el.className = el.className.split(" ").filter(x => x && !c.includes(x)).join(" ") },
    contains: c => el.className.split(" ").includes(c),
    toggle: (c, on) => { (on === undefined ? !el.classList.contains(c) : on) ? el.classList.add(c) : el.classList.remove(c) },
  };
  this.className = "";
}
Object.defineProperty(El.prototype, "children", { get() { return this.childNodes } });
Object.defineProperty(El.prototype, "firstChild", { get() { return this.childNodes[0] || null } });
Object.defineProperty(El.prototype, "textContent", {
  get() { return this._text + this.childNodes.map(c => c.textContent).join("") },
  set(v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(El.prototype, "innerHTML", { get() { throw new Error("innerHTML read") }, set() { throw new Error("innerHTML set") } });
Object.defineProperty(El.prototype, "href", { get() { return this.attrs.href ? new URL(this.attrs.href, "http://brain.test/panel").href : "" }, set(v) { this.attrs.href = String(v) } });
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); if (k === "class") this.className = String(v) };
El.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null };
El.prototype.hasAttribute = function (k) { return k in this.attrs };
El.prototype.removeAttribute = function (k) { delete this.attrs[k] };
El.prototype.addEventListener = function (t, f) { this.on[t] = f };
El.prototype.removeEventListener = function () {};
El.prototype.focus = function () {};
El.prototype.appendChild = function (c) { if (c.parentElement) c.remove(); c.parentElement = this; this.childNodes.push(c); return c };
El.prototype.append = function (...cs) { cs.forEach(c => typeof c === "string" ? (this._text += c) : this.appendChild(c)) };
El.prototype.insertBefore = function (c, ref) { if (c.parentElement) c.remove(); c.parentElement = this; const i = this.childNodes.indexOf(ref); this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c };
El.prototype.remove = function () { const p = this.parentElement; if (p) { p.childNodes.splice(p.childNodes.indexOf(this), 1); this.parentElement = null } };
El.prototype.replaceChildren = function (...cs) { this.childNodes.forEach(c => { c.parentElement = null }); this.childNodes = []; this._text = ""; cs.forEach(c => this.appendChild(c)) };
El.prototype.closest = function (sel) { for (let n = this; n; n = n.parentElement) if (matches(n, sel)) return n; return null };
El.prototype.matches = function (sel) { return matches(this, sel) };
El.prototype.querySelectorAll = function (sel) { const out = []; (function walk(n) { n.childNodes.forEach(c => { if (matches(c, sel)) out.push(c); walk(c) }) })(this); return out };
El.prototype.querySelector = function (sel) { return this.querySelectorAll(sel)[0] || null };
function one(el, simple) {
  return simple.split(/(?=[.[])/).every(p => p.startsWith(".") ? el.classList.contains(p.slice(1))
    : p.startsWith("[") ? el.hasAttribute(p.slice(1, -1)) : p === "*" || el.tagName === p.toUpperCase());
}
function matches(el, sel) {
  return sel.split(",").some(s => {
    const parts = s.trim().split(/\s*(>)\s*|\s+/).filter(Boolean);
    let i = parts.length - 1, n = el;
    if (!one(n, parts[i])) return false;
    for (i--; i >= 0; i--) {
      if (parts[i] === ">") { i--; n = n.parentElement; if (!n || !one(n, parts[i])) return false; continue }
      for (n = n.parentElement; n && !one(n, parts[i]); n = n.parentElement);
      if (!n) return false;
    }
    return true;
  });
}
function page() {
  const doc = { createElement: t => new El(t, doc), addEventListener() {}, removeEventListener() {},
    defaultView: { location: { href: "http://brain.test/panel?p=home" }, matchMedia: () => ({ matches: false, addEventListener() {} }) } };
  const frame = doc.createElement("div");
  const head = frame.appendChild(doc.createElement("div")); head.className = "shell-head";
  head.appendChild(doc.createElement("h1")).textContent = "Home";
  frame.appendChild(doc.createElement("div")).className = "shell-main";
  return frame;
}
const tick = () => new Promise(r => setTimeout(r, 30));
const sections = frame => frame.querySelectorAll("section").map(s => ({ s, title: (s.querySelector("h2") || {}).textContent }));
const boxOf = (frame, title) => (sections(frame).find(x => x.title === title) || {}).s || null;

// ── the brain as the person looking: what it is asked, and invented answers ───────────────────────────────────────────────
const DEAL_TYPE = { vouched: true, body: { kind: "Type", list_view: { bar: "stage",
  labels: { stage: { lead: "Lead", qualified: "Qualified", proposal: "Proposal", won: "Won", lost: "Lost" } } } } };
const WHERE = { all: [{ path: "record.stage", op: "ne", value: "won" }, { path: "record.stage", op: "ne", value: "lost" }] };
const OPEN_DEALS = { key: "sales_opendeals", package: "Sales", part: { key: "sales_opendeals", kind: "Deal", title: "Open deals", where: WHERE,
  number: { sum: "monthly_value", label: "USD per month" }, split: "stage", rows: { lim: 3, order: "-monthly_value", right: ["monthly_value", "stage"] } } };
const DEALS = [{ id: "d1", body: { name: "Northgate Data rollout", monthly_value: 3400, stage: "qualified" } },
  { id: "d2", body: { name: "Larkfield pilot", monthly_value: 1200, stage: "proposal" } },
  { id: "d3", body: { name: "Northgate Data audit", monthly_value: 0, stage: "lead" } }];
function brainOf({ boxes = [OPEN_DEALS], kinds = ["Deal"], tally, deals = DEALS } = {}) {
  const asked = [];
  return { asked,
    v1: p => { asked.push(p); return Promise.resolve(p.startsWith("/tally?kind=Deal") ? (tally || { buckets: [{ n: 3, v: 4600,
      groups: [{ value: "proposal", n: 1 }, { value: "qualified", n: 1 }, { value: "lead", n: 1 }] }], partial: false }) : null) },
    find: a => { asked.push(a); return Promise.resolve({ results: a.kind === "Deal" ? deals.filter(d => !a.where || !a.where.all
      || a.where.all.every(c => c.path !== "record.stage" || (c.op === "eq" ? d.body.stage === c.value : d.body.stage !== c.value))) : [] }) },
    byKey: k => Promise.resolve(k === "type:Deal" ? DEAL_TYPE : null),
    homeBoxes: () => Promise.resolve(boxes),
    installedKinds: () => Promise.resolve(kinds),
    whoami: () => Promise.resolve({ caller: "me" }),
    about: () => Promise.resolve(null),
  };
}
function mount(brain) {
  const frame = page();
  shellOverview.mount(frame, { overview: "home" }, brain, W, id => "?o=" + id, w => w && w.caller);
  return frame;
}

(async () => {
  // what the box asks, and what it draws
  let brain = brainOf(), frame = mount(brain);
  await tick(); await tick();
  const box = boxOf(frame, "Open deals");
  ok("the box is drawn with the package's own title", !!box, sections(frame).map(x => x.title));
  const tally = brain.asked.find(a => typeof a === "string" && a.startsWith("/tally?kind=Deal")) || "";
  const q = new URLSearchParams(tally.split("?")[1]);
  ok("one tally as the viewer: the kind, its where, the sum of its field, by its split",
     q.get("kind") === "Deal" && JSON.stringify(JSON.parse(q.get("where"))) === JSON.stringify(WHERE) && q.get("of") === "record.monthly_value"
     && q.get("agg") === "sum" && q.get("by") === "record.stage", tally);
  const total = box && box.querySelector(".hub-total");
  ok("its number is the sum with the package's label", total && total.textContent === (4600).toLocaleString() + "USD per month", total && total.textContent);
  const presses = box ? box.querySelectorAll(".hub-stages button") : [];
  ok("its stage presses follow the package's labels, each with its word and count",
     presses.map(b => b.textContent).join("|") === "Lead1|Qualified1|Proposal1", presses.map(b => b.textContent));
  const rowsFind = brain.asked.find(a => a && a.kind === "Deal");
  ok("one find for the rows: largest first by the field, its where, its lim",
     rowsFind && rowsFind.order === "record.monthly_value" && rowsFind.desc === true && rowsFind.lim === 3
     && JSON.stringify(rowsFind.where) === JSON.stringify(WHERE), rowsFind);
  const rows = box ? box.querySelectorAll(".hub-box-row") : [];
  ok("its rows link to each record with its first right-hand value",
     rows.map(r => r.textContent).join("|") === ["Northgate Data rollout" + (3400).toLocaleString(), "Larkfield pilot" + (1200).toLocaleString(), "Northgate Data audit0"].join("|")
     && rows[0].getAttribute("href") === "?o=d1", rows.map(r => r.textContent));
  // a press: the rows of that stage only
  brain.asked.length = 0;
  const qualified = presses.find(b => b.dataset.value === "qualified");
  if (qualified) qualified.onclick();
  await tick();
  const pressed = brain.asked.find(a => a && a.kind === "Deal");
  ok("a press finds that stage's records, within the box's where", pressed && JSON.stringify(pressed.where) === JSON.stringify({ all: [WHERE,
     { path: "record.stage", op: "eq", value: "qualified" }] }), pressed);
  ok("a press shows its stage's records only", box && box.querySelectorAll(".hub-selection .hub-box-row").map(r => r.textContent.replace(/[\d,.\s]+$/, "")).join("|") === "Northgate Data rollout",
     box && box.querySelectorAll(".hub-selection .hub-box-row").map(r => r.textContent));
  // the Shell's own boxes: left out when their kind is not installed, kept when the kinds are not known
  ok("with the installed kinds known, the Shell's own boxes of kinds not installed are left out",
     !sections(frame).some(x => x.title === W.hub_calls || x.title === W.hub_activity || x.title === W.hub_next), sections(frame).map(x => x.title));
  frame = mount(brainOf({ kinds: null }));
  await tick(); await tick();
  ok("with the installed kinds not known (a release not read), the Shell's own boxes stay",
     sections(frame).some(x => x.title === W.hub_activity || x.title === W.hub_next), sections(frame).map(x => x.title));

  // a partial count, and a box with nothing in sight
  frame = mount(brainOf({ tally: { buckets: [{ n: 500, v: 99, groups: [] }], partial: true } }));
  await tick(); await tick();
  const part = (boxOf(frame, "Open deals") || { querySelector: () => null }).querySelector(".hub-total");
  ok("a partial tally says the count with +, never a sum that may be short", part && part.textContent === "500+" + W.hub_box_count, part && part.textContent);
  frame = mount(brainOf({ tally: { buckets: [{ n: 0, v: 0, groups: [] }], partial: false }, deals: [] }));
  await tick(); await tick();
  ok("a box with no record in sight is left out", !boxOf(frame, "Open deals"), sections(frame).map(x => x.title));
  frame = mount(brainOf({ tally: { buckets: [], partial: false } }));
  await tick(); await tick();
  ok("a tally with no bucket leaves the box out", !boxOf(frame, "Open deals"), sections(frame).map(x => x.title));

  // a list's bar: the Type's view.bar, its values in the package's order, a value with no tab as plain text with its label
  const list = page();
  const tabs = list.querySelector(".shell-head").appendChild(list.ownerDocument.createElement("nav")); tabs.className = "shell-tabs";
  const tab = tabs.appendChild(list.ownerDocument.createElement("a")); tab.setAttribute("href", "?t=Deal&st=lead"); tab.textContent = "Lead";
  const barBrain = brainOf({ tally: { buckets: [{ n: 3, groups: [{ value: "won", n: 2 }, { value: "lead", n: 1 }] }], partial: false } });
  barBrain.v1 = p => { barBrain.asked.push(p); return Promise.resolve(p.startsWith("/tally?kind=Deal&by=record.stage")
    ? { buckets: [{ n: 3, groups: [{ value: "won", n: 2 }, { value: "lead", n: 1 }] }], partial: false } : null) };
  shellOverview.mount(list, { overview: "Deal" }, barBrain, W, id => "?o=" + id, w => w && w.caller);
  await tick(); await tick();
  const bar = list.querySelector(".hub-distribution");
  ok("a list's bar is drawn from its Type's view.bar", !!bar, barBrain.asked);
  const parts = bar ? bar.childNodes.filter(n => n.tagName !== "STRONG" && n.tagName !== "DIV") : [];
  ok("its values in the package's order: a tab's value a link, one with no tab plain text with its label",
     parts.map(n => n.tagName + ":" + n.textContent).join("|") === "A:Lead1|SPAN:Won2", parts.map(n => n.tagName + ":" + n.textContent));

  console.log(failed ? failed + " failed" : "homedraw all passed");
  process.exit(failed ? 1 : 0);
})();
