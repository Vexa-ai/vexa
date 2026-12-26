// node brain/packages/shell/tests/switches_test.js · Switches: items each on or off, a press calls the page's declared
// tool with its args, the item's key in the on or off arg and [] in the other; refused, it goes back; fixed is never pressed. And
// page.group, the template a group's page is filled from. Through C.draw with the compiled contract and the catalog. Test data only.
const path = require("path"), { execFileSync } = require("child_process");
require("./compiled.js");
const C = require("../ui/compose.js"), CAT = require("../ui/catalog.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {},
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get childNodes() { return this.children },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) {}, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  appendChild(c) { if (c.parentNode && c.parentNode.children) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c },
  insertBefore(c, ref) { this.appendChild(c); const i = this.children.indexOf(ref); if (i >= 0) { this.children.pop(); this.children.splice(i, 0, c) } return c }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {},
  querySelector(sel) { return find(this, sel.replace(/^\./, ""), true) }, querySelectorAll() { return [] } }; return e }
const body = { getAttribute: (k) => k === "data-shell-home" ? home : null }; let home = null;
const doc = { createElement: El, createTextNode: (t) => ({ textContent: String(t) }), body };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
(async () => {
  ok("contract: switches takes items, tool, on, off, args, empty, note", !!K.components.switches && ["items", "tool", "on", "off", "args", "empty", "note"].every((k) => !!K.components.switches.props[k]), K.components.switches);
  const items = [{ key: "A", label: "Alpha", on: "on", fixed: "off" }, { key: "B", label: "Beta", on: "off", fixed: "off" }, { key: "C", label: "Core", on: "on", fixed: "on" }];
  const page = CAT.fill("page.group", { title: "Team", heading: "Parts", note: "Always", items: items, args: [{ name: "group", value: "g1" }] });
  const cp = { v: "composition.v1", reads: {}, page: page };
  ok("page.group: the template fills to a page the catalog and the contract take", !!page && CAT.page(page, "/page").length === 0 && C.check(cp, K).length === 0, [CAT.page(page, "/page"), C.check(cp, K)]);
  const sent = []; let refuse = false;
  const B = { ask: async () => ({}), href: (k) => "?o=" + k, tool: (name, args) => { sent.push([name, args]); return refuse ? Promise.reject(new Error("no")) : Promise.resolve({}) } };
  const d = await C.draw(doc, cp, K, B, "x");
  const rows = all(d.el, "shell-switches-item"), sw = (i) => all(rows[i], "shell-switch")[0];
  ok("drawn: one row an item, its label, its switch on or off", rows.length === 3 && rows.map((r) => all(r, "shell-switches-label")[0].textContent).join() === "Alpha,Beta,Core"
     && sw(0).attrs["aria-checked"] === "true" && sw(1).attrs["aria-checked"] === "false" && sw(0).attrs.role === "switch", rows.length);
  ok("fixed: drawn, never pressed, its note as tooltip", sw(2).disabled === true && sw(2).attrs.title === "Always" && !sw(2).ls.click);
  sw(1).ls.click({}); await new Promise((r) => setTimeout(r, 5));
  ok("a press on: the tool with the page's args, the key in on, [] in off and in empty", JSON.stringify(sent[0]) === '["set_workspace_packages",{"group":"g1","only":[],"turn_on":["B"],"turn_off":[]}]'
     && sw(1).attrs["aria-checked"] === "true" && !sw(1).disabled, sent[0]);
  sw(0).ls.click({}); await new Promise((r) => setTimeout(r, 5));
  ok("a press off: the key in off", JSON.stringify(sent[1][1]) === '{"group":"g1","only":[],"turn_on":[],"turn_off":["A"]}' && sw(0).attrs["aria-checked"] === "false", sent[1]);
  refuse = true; sw(0).ls.click({}); await new Promise((r) => setTimeout(r, 5));
  ok("refused: the switch goes back", sw(0).attrs["aria-checked"] === "false" && !sw(0).disabled && sent.length === 3);
  const none = await C.draw(doc, cp, K, { ask: async () => ({}), href: (k) => "?o=" + k }, "x");
  ok("no tool to call: every switch drawn, none pressed", all(none.el, "shell-switch").every((x) => x.disabled === true));
  // the engine's own list (SWITCH_TOOLS): a tool not on it is never run, whatever the page's data says; an arg it does not take is dropped
  const sent2 = [], B2 = { ask: async () => ({}), href: (k) => "?o=" + k, tool: (name, args) => { sent2.push([name, args]); return Promise.resolve({}) } };
  const sw2 = (p) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "T" }, kids: [{ c: "switches", p: Object.assign({ items: [{ key: "K", label: "K", on: "off", fixed: "off" }] }, p) }] } });
  const other = await C.draw(doc, sw2({ tool: "delete_meeting", on: "turn_on", off: "turn_off", args: [{ name: "on", value: "m1" }] }), K, B2, "x");
  const os = all(other.el, "shell-switch")[0];
  ok("a tool not on the engine's list: its switch drawn, never pressed, nothing run", os && os.disabled === true && !os.ls.click && sent2.length === 0, os && os.disabled);
  const odd = await C.draw(doc, sw2({ tool: "set_workspace_packages", on: "turn_on", off: "share_page" }), K, B2, "x");
  ok("an on or off arg the tool does not take: no press", all(odd.el, "shell-switch")[0].disabled === true);
  const extra = await C.draw(doc, sw2({ tool: "set_workspace_packages", on: "turn_on", off: "turn_off", empty: "only, notify",
    args: [{ name: "group", value: "g1" }, { name: "send_to", value: "a@b.test" }] }), K, B2, "x");
  all(extra.el, "shell-switch")[0].ls.click({}); await new Promise((r) => setTimeout(r, 5));
  ok("args the tool does not take are dropped; the allowed tool still runs", sent2.length === 1
     && JSON.stringify(sent2[0]) === '["set_workspace_packages",{"group":"g1","only":[],"turn_on":["K"],"turn_off":[]}]', sent2);
  console.log(fails ? fails + " failed" : "switches all passed"); process.exitCode = fails ? 1 : 0;
})().catch((e) => { console.error(e); process.exitCode = 1 });
