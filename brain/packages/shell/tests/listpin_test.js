// node brain/packages/shell/tests/listpin_test.js · Pin on a list page. A list page's head offers Pin: the page's route goes to the
// package that keeps lists (the host's pinList, its declared tool, one record a route), and the record it answers is pinned as any
// page; a list of the user's own open is pinned as it is. A record whose Type's view says it opens as a list (opens_as_list) links
// to that list, never to its own page. The engine names no package's Type or fields. Names here are the test's own (Request,
// Contact, Kept)
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } };
const path = require("path");
const CW = require("./compiled.js");
const host = require("../ui/host.js");
const { mount, sidebar, partsIn, listPinOf, opensOf, PINS_KEY } = require("../ui/sidebar.js");
const CONTRACT = JSON.parse(require("child_process").execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }));
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const L = CW.LABELS, IN = 133, J = JSON.stringify;
const LIST = "11111111-2222-4333-8444-555555555555", LIST2 = "11111111-2222-4333-8444-666666666666", LIST3 = "11111111-2222-4333-8444-777777777777";
const ROUTE = { t: "Contact", st: "", s: "", l: "" }, SPEC = { route: ROUTE, name: "Contacts" };
const DECL = { type: "row_type", stage: "stage", sort: "order_by", view: "view", narrows: "where" };

// ── a fake DOM, as pagebar_test's ───────────────────────────────────────────────────────────────────────────────────────
function El(tag) {
  const e = { tagName: String(tag).toUpperCase(), childNodes: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, style: {}, hidden: false, dataset: {},
    get children() { return this.childNodes }, get firstChild() { return this.childNodes[0] || null }, get lastChild() { return this.childNodes[this.childNodes.length - 1] || null },
    get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null },
    get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
    get classList() { const s = this; return { add: (...c) => c.forEach((x) => s.cls.add(x)), remove: (...c) => c.forEach((x) => s.cls.delete(x)),
      toggle: (c, on) => { if (on === undefined ? !s.cls.has(c) : on) s.cls.add(c); else s.cls.delete(c) }, contains: (c) => s.cls.has(c) } },
    _text: "", get textContent() { return this._text + this.childNodes.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.childNodes = [] },
    set innerHTML(v) { e.html = true }, get innerHTML() { return "" },
    setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
    appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c },
    insertBefore(c, r) { if (!r) return this.appendChild(c); if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.splice(this.childNodes.indexOf(r), 0, c); return c },
    replaceChild(n, o) { const i = this.childNodes.indexOf(o); if (n.parentNode) n.parentNode.removeChild(n); n.parentNode = this; if (i >= 0) { this.childNodes[i] = n; o.parentNode = null } else this.childNodes.push(n); return o },
    removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c }, remove() { if (this.parentNode) this.parentNode.removeChild(this) },
    addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, querySelector() { return null }, querySelectorAll() { return [] },
    closest() { return null }, matches() { return false }, focus() {}, contains() { return false }, getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0 } } };
  return e;
}
const win = { matchMedia: () => ({ matches: false, addEventListener() {} }), localStorage: { getItem: () => null, setItem() {} }, addEventListener() {}, removeEventListener() {}, scrollTo() {},
  requestAnimationFrame: () => 0, getComputedStyle: () => ({}) };
const body = El("body"), doc = { body, documentElement: El("html"), defaultView: win, title: "", createElement: El, createElementNS: (ns, t) => El(t),
  createTextNode: (t) => { const n = El("#text"); n._text = String(t); return n }, addEventListener() {}, removeEventListener() {},
  querySelector: () => null, querySelectorAll: () => [], get activeElement() { return null } };
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: () => Promise.resolve() } }, configurable: true });
const realTimeout = setTimeout; global.setTimeout = () => 0; global.clearTimeout = () => {};
const all = (n, f, out = []) => { if (f(n)) out.push(n); n.childNodes.forEach((k) => all(k, f, out)); return out };
const tick = () => new Promise((r) => setImmediate(r));
const PAGE = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Contacts" }, kids: [] } };

function frameWith(model, noPinList) {
  const root = El("div"), w = { writes: [], asked: [], made: [], pinned: 0 };
  const o = { brain: {}, contract: CONTRACT, model: model, viewer: { id: "me" }, words: CW.WORDS, icons: CW.ICONS,
    write: (ops) => { w.writes.push(ops); return Promise.resolve({ results: [] }) }, pinned: () => { w.pinned++; return null } };
  if (!noPinList) o.pinList = (route, name) => { w.asked.push([route, name]); return Promise.resolve(w.made.shift() || null) };
  w.f = mount(doc, root, o);
  w.pin = () => all(root, (x) => x.cls.has("shell-pin-btn"))[0];
  w.press = async () => { w.pin().ls.click({ preventDefault() {}, stopPropagation() {} }); for (let i = 0; i < 6; i++) await tick() };
  return w;
}

(async function () {
  // ── the engine: what a list page's pin may be, and which pinned record a list page is ──────────────────────────────────
  ok("listPinOf: a record already made is pinned by its id", J(listPinOf({ id: LIST.toUpperCase() })) === J({ id: LIST }), listPinOf({ id: LIST }));
  ok("listPinOf: a list page is its route and the name it shows", J(listPinOf({ route: { t: "Request", st: "waiting", s: "-at", l: "v1" }, name: " Requests " }))
     === J({ route: { t: "Request", st: "waiting", s: "-at", l: "v1" }, name: "Requests" }), listPinOf({ route: { t: "Request", st: "waiting", s: "-at", l: "v1" }, name: "Requests" }));
  ok("listPinOf: no Type, a Type or part that is none, no name, or no id: no press",
     [null, undefined, "x", { route: { t: "" }, name: "N" }, { route: { t: "contact" }, name: "N" }, { route: { t: "Contact", st: "Won" }, name: "N" },
      { route: { t: "Contact", l: "v9" }, name: "N" }, { route: { t: "Contact", s: "a b" }, name: "N" }, { route: ROUTE, name: " " }, { route: ROUTE }, { id: "nope" }, { key: "shell:list:Contact", body: {} }]
       .every((p) => listPinOf(p) === null));
  const o1 = opensOf(DECL, { kind: "Kept", name: "Waiting", row_type: "Request", stage: "waiting", order_by: "-at", view: "", where: {} });
  ok("opensOf: the route the declared fields name; no narrowing: that route itself", J(o1) === J({ t: "Request", st: "waiting", s: "-at", l: "", exact: true }), o1);
  const o2 = opensOf(DECL, { kind: "Kept", name: "Mine", row_type: "Request", where: { all: [{ path: "record.owner", op: "eq", value: "me" }] } });
  ok("opensOf: one its narrows field narrows further: its route, not that route itself", o2 && o2.t === "Request" && o2.st === "" && o2.exact === false, o2);
  ok("opensOf: a field a value does not fit, no Type, or no declaration: none",
     opensOf(DECL, { row_type: "Request", stage: "Won" }) === null && opensOf(DECL, { stage: "x" }) === null && opensOf(null, { row_type: "Request" }) === null
     && opensOf({ type: "Row Type" }, { "Row Type": "Request" }) === null && opensOf([], { row_type: "Request" }) === null);
  ok("opensOf: a declaration with only the Type: the list of the record's id", J(opensOf({ type: "row_type" }, { row_type: "Request", where: { x: 1 } })) === J({ t: "Request", st: "", s: "", l: "", exact: true }));

  // ── the press ─────────────────────────────────────────────────────────────────────────────────────────────────────────
  let w = frameWith({ entries: [], pins: "P" });
  await w.f.show(PAGE, null, { label: "Contacts", ref: "Contact" }); await tick();
  ok("a list page that names no pin: no Pin (as before)", w.pin().hidden === true);
  await w.f.show(PAGE, null, { label: "Contacts", ref: "Contact", pin: { route: { t: "x" }, name: "N" } }); await tick();
  ok("a pin the engine refuses: no Pin", w.pin().hidden === true);
  await w.f.show(PAGE, null, { label: "Contacts", ref: "Contact", pin: SPEC }); await tick();
  ok("a list page's head offers Pin", w.pin().hidden === false && w.pin().textContent === L.pin_page && w.pin().getAttribute("aria-pressed") === "false", [w.pin().hidden, w.pin().textContent]);
  w.made.push(LIST.toUpperCase());
  await w.press();
  ok("Pin: the host is asked for the route's record, with the name it shows", J(w.asked) === J([[ROUTE, "Contacts"]]), w.asked);
  ok("Pin: the record it answers pinned by the Shell's own write, and nothing else written", w.writes.length === 1 && J(w.writes[0]) === J([{ op: "link", src: "P", dst: LIST, kind: IN }]), w.writes);
  ok("Pin: the sidebar is read again", w.pinned === 1, w.pinned);
  w.f.menu({ entries: [{ pin: "pinned", id: LIST, kind: "Kept", label: "Contacts", opens: Object.assign({ exact: true }, ROUTE) }], pins: "P" }); await tick();
  ok("once the sidebar has a pinned record that opens as this page: Pinned, pressed", w.pin().textContent === (L.pinned_page || L.unpin_page) && w.pin().getAttribute("aria-pressed") === "true", w.pin().textContent);
  await w.press();
  ok("Unpin: the pin goes, the record stays, the host is not asked again", w.writes.length === 2 && J(w.writes[1]) === J([{ op: "unlink", src: "P", dst: LIST, kind: IN }]) && w.asked.length === 1, w.writes[1]);
  w.f.menu({ entries: [{ pin: "pinned", id: LIST2, kind: "Kept", label: "Mine", opens: Object.assign({}, ROUTE, { exact: false }) }], pins: "P" }); await tick();
  ok("a pinned list that narrows this page further is not this page: Pin", w.pin().getAttribute("aria-pressed") === "false");
  w.f.menu({ entries: [{ pin: "pinned", id: LIST2, kind: "Kept", label: "Contacts", opens: Object.assign({}, ROUTE, { s: "name", exact: true }) }], pins: "P" }); await tick();
  ok("one of another order is not this page: Pin", w.pin().getAttribute("aria-pressed") === "false");
  w.made.push(null); await w.press();
  ok("the host answers no record (refused, no such tool): nothing is written", w.writes.length === 2 && w.asked.length === 2, w.writes.length);

  await w.f.show(PAGE, "rec1", { label: "Contacts", ref: "Contact", pin: SPEC }); await tick();
  await w.press();
  ok("a record's own page pins the record, whatever its list names", J(w.writes[2]) === J([{ op: "link", src: "P", dst: "rec1", kind: IN }]) && w.asked.length === 2, w.writes[2]);

  w.f.menu({ entries: [{ pin: "pinned", id: LIST, kind: "Kept", label: "Contacts" }], pins: "P" });
  await w.f.show(PAGE, null, { label: "Contacts", ref: "Contact", pin: { id: LIST } }); await tick();
  ok("a list of the user's own open, pinned: Pinned", w.pin().getAttribute("aria-pressed") === "true");

  const n = frameWith({ entries: [], pins: null });
  await n.f.show(PAGE, null, { label: "Contacts", ref: "Contact", pin: SPEC }); await tick();
  n.made.push(LIST3);
  await n.press();
  ok("no Pins yet: the Pins and the pin in one write", n.writes.length === 1 && n.writes[0].length === 2 && n.writes[0][0].key === PINS_KEY
     && J(n.writes[0][1]) === J({ op: "link", src: "pins", dst: LIST3, kind: IN }), n.writes);
  const q = frameWith({ entries: [], pins: "P" }, true);
  await q.f.show(PAGE, null, { label: "Contacts", ref: "Contact", pin: SPEC }); await tick();
  ok("no host to ask (no pinList): no Pin on a list page", q.pin().hidden === true);
  await q.f.show(PAGE, "rec1", { label: "Contacts", ref: "Contact" }); await tick();
  ok("no pinList: a record's page keeps its Pin", q.pin().hidden === false);

  // ── the host: a pinned list's link, a list page's pin, the tool it asks ─────────────────────────────────────────────────
  const link = (o) => host.listLink({ pin: "pinned", id: LIST, kind: "Kept", label: "x", opens: o });
  ok("a record that opens as a list links to it with its own id: ?t=<Type>&l=<id>, never ?o=", /\?t=Contact&l=11111111-2222-4333-8444-555555555555$/.test(link(Object.assign({ exact: true }, ROUTE))), link(ROUTE));
  ok("its tab and order ride in the link", /\?t=Request&st=waiting&s=-at&l=11111111-2222-4333-8444-555555555555$/.test(link({ t: "Request", st: "waiting", s: "-at", l: "" })), link({ t: "Request", st: "waiting", s: "-at", l: "" }));
  ok("a Type's own view: the link opens that view", /\?t=Request&l=v1$/.test(link({ t: "Request", st: "", s: "", l: "v1" })), link({ t: "Request", st: "", s: "", l: "v1" }));
  ok("a pinned record that does not open as a list, or a shown entry: not a list's link",
     host.listLink({ pin: "pinned", id: LIST, kind: "Kept" }) === null && host.listLink({ pin: "shown", kind: "Kept", opens: ROUTE }) === null
     && host.listLink({ pin: "pinned", id: LIST, opens: { t: "x y" } }) === null);
  ok("the engine names no package's Type for this", !/SavedList/.test(require("fs").readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8")));

  const FLOW = { field: "stage", stages: { open: { kind: "active", start: true }, waiting: { kind: "resting" }, solved: { kind: "final" } } };
  const TYPE = { kind: "Type", list_view: { cuts: { went_wrong: { label: "Went wrong", exists: "failed" } } } };
  ok("savedStage: the stage its where asks for", host.savedStage({ all: [{ path: "record.stage", op: "eq", value: "waiting" }] }, FLOW, TYPE) === "waiting");
  ok("savedStage: a cut its where asks for", host.savedStage({ all: [{ path: "record.failed", op: "exists" }] }, FLOW, TYPE) === "went_wrong");
  ok("savedStage: none named, every stage (never the start stage as well)", host.savedStage({}, FLOW, TYPE) === "all" && host.savedStage(null, FLOW, TYPE) === "all"
     && host.savedStage({ all: [{ path: "record.stage", op: "eq", value: "nope" }] }, FLOW, TYPE) === "all");
  ok("savedStage: no Flow, no tab", host.savedStage({}, null, TYPE) === null);

  const plain = host.listPinOf({ type: "Contact" }, { label: "Contacts" }, null, null, null, null, []);
  ok("a list page's pin: its route and its title", J(plain) === J({ route: { t: "Contact", st: "", s: "", l: "" }, name: "Contacts" }), plain);
  const st = host.listPinOf({ type: "Request", sort: "-at" }, { label: "Requests" }, FLOW, "waiting", {}, null, []);
  ok("a stage tab: the tab shown, its order, the tab in its name", J(st) === J({ route: { t: "Request", st: "waiting", s: "-at", l: "" }, name: "Requests \u00b7 Waiting" }), st);
  const opened = host.listPinOf({ type: "Request" }, { label: "Requests" }, FLOW, "open", {}, null, []);
  ok("no tab asked: the tab the page opened on", opened.route.st === "open", opened);
  const cut = host.listPinOf({ type: "Request" }, { label: "Requests" }, FLOW, "went_wrong", TYPE.list_view, null, ["went_wrong"]);
  ok("a cut tab: its name in the route, its label in the name", cut.route.st === "went_wrong" && cut.name === "Requests \u00b7 Went wrong", cut);
  const allTab = host.listPinOf({ type: "Request" }, { label: "Requests" }, FLOW, "all", {}, null, []);
  ok("every stage: all, and the title alone", allTab.route.st === "all" && allTab.name === "Requests", allTab);
  const vw = host.listPinOf({ type: "Contact", list: "v0" }, { label: "Contacts" }, null, null, null, { id: "v0", name: "Mine" }, []);
  ok("a Type's own view: its id in the route, its name", vw.route.l === "v0" && vw.name === "Contacts \u00b7 Mine", vw);
  ok("a list of the user's own open: pinned as it is", J(host.listPinOf({ type: "Contact", list: LIST }, { label: "Contacts" }, null, null, null, null, [])) === J({ id: LIST }));
  ok("no Entry or no Type: no pin", host.listPinOf({ type: "Contact" }, null, null, null, null, null, []) === undefined);
  const calls = [];
  const fakeBrain = (answer) => ({ tool: (nm, args) => { calls.push([nm, args]); return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer) } });
  let got = await host.pinListWith(fakeBrain({ structuredContent: { tool: "t", results: [{ id: LIST.toUpperCase(), rev: 1 }] } }))({ t: "Request", st: "waiting", s: "-at", l: "" }, "Requests \u00b7 Waiting");
  ok("pinList: the declared tool pin_list with the route's parts and the name; the id it answers", got === LIST
     && J(calls[0]) === J(["pin_list", { row_type: "Request", stage: "waiting", order: "-at", view: "", name: "Requests \u00b7 Waiting" }]), [got, calls[0]]);
  got = await host.pinListWith(fakeBrain({ structuredContent: { results: [{ id: LIST2, rev: 2, existing: true }] } }))(ROUTE, "Contacts");
  ok("pinList: the same page again: the record made the first time", got === LIST2, got);
  ok("pinList: refused, or an answer with no id: null", await host.pinListWith(fakeBrain(new Error("refused")))(ROUTE, "P") === null
     && await host.pinListWith(fakeBrain({ structuredContent: { results: [] } }))(ROUTE, "P") === null && await host.pinListWith(fakeBrain({ isError: true }))(ROUTE, "P") === null);

  // the list route of one of the user's own lists, on a Flow's Type: its own where, never the start stage as well
  global.setTimeout = realTimeout;
  const OP = "0a000000-0000-4000-8000-000000000001", finds = [];
  let savedBody = { kind: "SavedList", name: "Open ones", row_type: "Request", where: {} };
  const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u === "/v1/health") return j({ operator: OP });
    if (u.startsWith("/v1/nodes?key=type%3ARequest")) return j({ nodes: [{ id: "t", by: OP, vouched: true, body: J(TYPE) }] });
    if (u.startsWith("/v1/nodes?key=kind%3ARequest")) return j({ nodes: [{ id: "k", by: OP, vouched: true, body: J({ base: { flow: FLOW } }) }] });
    if (u.startsWith("/v1/node/" + LIST)) return j({ id: LIST, by: "me", rev: 1, body: J(savedBody), facts: [], links: [] });
    if (u.startsWith("/v1/find?")) { finds.push(decodeURIComponent(u)); return j({ results: [], cursor: null }) }
    return j({ nodes: [], missing: [] }) };
  let brain = host.makeBrain(f, () => {});
  let pg = await brain.ofType("Request", null, null, null, LIST);
  ok("a list with no stage of its own opens on every stage", pg && pg.stage === "all" && (finds[finds.length - 1] || "").indexOf("record.stage") < 0, [pg && pg.stage, finds[finds.length - 1]]);
  savedBody = Object.assign({}, savedBody, { where: { all: [{ path: "record.stage", op: "eq", value: "waiting" }] } });
  brain = host.makeBrain(f, () => {});
  pg = await brain.ofType("Request", null, null, null, LIST);
  ok("a list of one stage opens on that stage's tab", pg && pg.stage === "waiting" && (finds[finds.length - 1] || "").indexOf('"value":"waiting"') > 0, [pg && pg.stage, finds[finds.length - 1]]);
  brain = host.makeBrain(f, () => {});
  pg = await brain.ofType("Request", null, null, "solved", LIST);
  ok("a tab its link names still wins", pg && pg.stage === "solved", pg && pg.stage);

  // ── the sidebar: a pinned list carries its rows' Type; a list the user placed in the main list folds under its section ─────
  const ME = "me";
  function installed(id, name, uses, entries, types) {
    return [{ id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: "everyone",
              sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
            { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } }];
  }
  const PACKAGES = [
    installed("i-base", "Base", {}, [], ["Installed"]),
    installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Settings", reads: "settings", fixed: true, last: true }]),
    installed("i-p1", "P1", { Shell: "^1.0" }, [{ label: "Others", kind: "Other", icon: "people", under: "crm", rank: 20 },
      { label: "Contacts", kind: "Contact", icon: "people", under: "crm", rank: 60 }], ["Other", "Contact"]),
    installed("i-l", "L1", { Shell: "^1.0" }, [], ["Kept"]),
  ];
  function world(facts) {
    const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } },
                      list: { id: LIST, by: ME, body: { kind: "Kept", name: "Contacts", row_type: "Contact", stage: "", view: "", order_by: "", where: {} }, facts: [] },
                      "type:Kept": { id: "tk", by: OP, vouched: true, body: { kind: "Type", name: "Kept", list_view: { opens_as_list: DECL } } } };
    PACKAGES.forEach(function (pair) { records["installed:" + pair[0].body.package] = pair[0]; records["release:" + pair[0].body.release] = pair[1] });
    const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: facts || [], links: [{ dir: "out", kind: IN, by: ME, id: LIST }] };
    return { operator: async () => OP, byKey: async (key) => records[key] || null,
      byId: async (id) => Object.values(records).find((r) => r.id === id) || null,
      members: async (id) => id === "p" ? PACKAGES.map((pair) => pair[0].id) : [],
      whoami: async () => ({ caller: ME, groups: [] }), own: async (key) => key === PINS_KEY ? pins : null,
      waiting: async () => null, shared: async () => null };
  }
  const m0 = await sidebar(world());
  const pl = m0.entries.filter((e) => e.pin === "pinned")[0];
  ok("a pinned record whose Type's view says it opens as a list carries that list's route", pl && pl.id === LIST && pl.label === "Contacts"
     && J(pl.opens) === J({ t: "Contact", st: "", s: "", l: "", exact: true }), pl);
  const part0 = m0.entries.filter((e) => e.kind === "Contact")[0];
  ok("a list ranked past the menu goes under More (its rank kept)", part0 && part0.more === true, part0);
  const m1 = await sidebar(world([{ by: ME, body: { kind: "placed", main: ["P1:Contact"], more: [] } }]));
  const part1 = m1.entries.filter((e) => e.kind === "Contact")[0];
  ok("placed in the main list by the user: no longer under More", part1 && part1.more !== true, part1);
  const groupTabs = (m) => partsIn(m.entries, "crm").map((e) => e.package + ":" + e.kind);
  ok("placed: its group lists it beside the others (its page's tabs)", J(groupTabs(m1)) === J(["P1:Other", "P1:Contact"]), groupTabs(m1));
  ok("not placed: its group leaves it to Settings' fold", groupTabs(m0).indexOf("P1:Contact") < 0, groupTabs(m0));

  console.log(fails ? fails + " failed" : "listpin all passed"); process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL threw " + (e && e.stack)); process.exit(1) });
