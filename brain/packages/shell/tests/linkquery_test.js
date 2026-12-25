// node brain/packages/shell/tests/linkquery_test.js · a links item's query (its name to a value or a read's field, URL-encoded after a
// fixed https or this site's own address, never moving its host or path; no value, no link) and the own read (the signed-in
// viewer's own record as a read's anchor, with the ends a hop names: the viewer, then their account). Test data only.
const fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
const W = require("./compiled.js");
const C = require("../ui/compose.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
let htmlSet = 0;
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {}, disabled: false,
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) { htmlSet++ }, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  appendChild(c) { if (c.parentNode && c.parentNode.children) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c },
  insertBefore(c, ref) { this.appendChild(c); const i = this.children.indexOf(ref); if (i >= 0) { this.children.pop(); this.children.splice(i, 0, c) } return c }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, focus() {},
  querySelector(sel) { const c = sel.replace(/^\./, ""); return find(this, c, true) }, querySelectorAll() { return [] } }; return e }
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t }) };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const anchors = (e, out = []) => { if (e && e.tagName === "a") out.push(e); ((e && e.children) || []).forEach((x) => anchors(x, out)); return out };

const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const host = require("../ui/host.js");
const ME = "11111111-1111-4111-8111-111111111111", ACCT = "22222222-2222-4222-8222-222222222222", OTHER = "33333333-3333-4333-8333-333333333333";
const SUBJ = "99999999-8888-7777-6666-555555555555";
const comp = (reads, items, title) => ({ v: "composition.v1", reads: reads || {}, page: { c: "frame", p: { title: "Plan" }, kids: [{ c: "links", p: { title: title || "Links", items: items } }] } });
const brainOf = (data) => ({ ask: async (call, args) => data[call] });
const linkIn = async (items, reads, data) => { const d = await C.draw(doc, comp(reads || {}, items), K, brainOf(data || {}), SUBJ); return anchors(d.el).filter((a) => a.cls.has("shell-link-item")) };
const missIn = async (items) => { const d = await C.draw(doc, comp({}, items), K, brainOf({}), SUBJ); return all(d.el, "shell-link-miss") };
const PAY = "https://pay.example/test_abc";

(async function () {
  try {
    // 1 · a link's query: URL-encoded, after the fixed address; its host and path never change
    let a = await linkIn([{ name: "Pay", to: PAY, query: { account_ref: ACCT } }]);
    ok("a query is added after the address", a.length === 1 && a[0].attrs.href === PAY + "?account_ref=" + ACCT, a.map((x) => x.attrs.href));
    a = await linkIn([{ name: "Pay", to: PAY + "?prefilled=1", query: { ref: "a b&c=d/../x#y" } }]);
    const u = a[0] && new URL(a[0].attrs.href);
    ok("a value is encoded: & = / # never make a new pair, path or fragment", u && u.host === "pay.example" && u.pathname === "/test_abc" && u.hash === "" && u.searchParams.get("ref") === "a b&c=d/../x#y" && u.searchParams.get("prefilled") === "1" && [...u.searchParams.keys()].length === 2, a[0] && a[0].attrs.href);
    a = await linkIn([{ name: "Pay", to: PAY, query: { n: 42 } }]);
    ok("a number is a value", a[0] && a[0].attrs.href === PAY + "?n=42", a[0] && a[0].attrs.href);
    // a read's field: the viewer's account, from the page's own read
    a = await linkIn([{ name: "Pay", to: PAY, query: { account_ref: { read: "me", of: "/0/account" } } }],
      { me: { call: "own", args: { each: { pick: { account: { $first: { $ends: "@", kind: "Account" } } }, hops: ["Account"] } } } },
      { own: [{ key: ME, account: ACCT }] });
    ok("a query value may be a read's field (the viewer's account)", a[0] && a[0].attrs.href === PAY + "?account_ref=" + ACCT, a.map((x) => x.attrs.href));
    // never a link without its query
    let m = await missIn([{ name: "Pay", to: PAY, query: { account_ref: "" } }]);
    ok("a value not there: no link at all, drawn as missing", m.length === 1, m.length);
    m = await missIn([{ name: "Pay", to: PAY, query: { "a b": "x" } }]);
    ok("a name not plain: no link", m.length === 1, m.length);
    m = await missIn([{ name: "Pay", to: PAY, query: {} }]);
    ok("an empty query: no link", m.length === 1, m.length);
    m = await missIn([{ name: "Pay", to: PAY, query: { a: "1", b: "1", c: "1", d: "1", e: "1", f: "1", g: "1", h: "1", i: "1" } }]);
    ok("more than 8 pairs: no link", m.length === 1, m.length);
    m = await missIn([{ name: "Pay", to: PAY + "#top", query: { a: "1" } }]);
    ok("an address with a #: no link", m.length === 1, m.length);
    m = await missIn([{ name: "Pay", to: PAY, query: "account_ref=x" }]);
    ok("a query that is no map: no link", m.length === 1, m.length);
    for (const bad of ["javascript:alert(1)", "//evil.test", "http://x.test", "data:text/html,x"]) {
      m = await missIn([{ name: "Pay", to: bad, query: { a: "1" } }]);
      ok("a query never makes a link of a bad address: " + bad, m.length === 1, m.length);
    }
    a = await linkIn([{ name: "Plan", to: OTHER, query: { tab: "x" } }]);
    ok("a record's own address takes a query too (this site's own, its own ?o= kept)", a[0] && /^\/[^\/]/.test(a[0].attrs.href) && a[0].attrs.href.endsWith("?o=" + OTHER + "&tab=x"), a[0] && a[0].attrs.href);
    a = await linkIn([{ name: "Pay", to: PAY }]);
    ok("no query: the link as before", a[0] && a[0].attrs.href === PAY, a[0] && a[0].attrs.href);

    // 2 · the own read's check
    const own = (args, extra) => comp({ me: Object.assign({ call: "own", args: args }, extra || {}) }, []);
    ok("check: an own read with picks and hops passes", C.check(own({ each: { pick: { account: { $first: { $ends: "@", kind: "Account" } } }, hops: ["Account"] } }), K).length === 0, C.check(own({ each: { pick: {} } }), K));
    ok("check: an own read with no picks is refused", C.check(own({ each: {} }), K).some((x) => /picks its row fields/.test(x)), null);
    ok("check: an own read takes no other arg (no id to read another's record)", C.check(own({ each: { pick: {} }, node: OTHER }), K).some((x) => /unknown arg node/.test(x)), null);
    ok("check: hops are kind names", C.check(own({ each: { pick: {}, hops: ["x y"] } }), K).some((x) => /hops/.test(x)), null);
    ok("check: an own read is never a drawer's", C.check(own({ each: { pick: {} } }, { pick: "d" }), K).some((x) => /never a drawer/.test(x)), null);

    // 3 · host.js answers it: the signed-in record by whoami, never an id the page names
    let asked = [], whoNode = { id: ME, body: JSON.stringify({ kind: "Person", name: "Me" }) };
    const f = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams;
      if (u.startsWith("/v1/health")) return j({ operator: OTHER });
      if (u.startsWith("/v1/whoami")) return j({ caller: ME, node: whoNode, groups: [] });
      if (u.startsWith("/v1/nodes?") && q.get("ids")) return j({ nodes: q.get("ids").split(",").map((id) => ({ id: id, rev: 1, body: JSON.stringify({ kind: "Person", name: "Me", plan: "x" }),
        links: [{ kind: 120, dir: "out", node: { id: ACCT, rev: 1, body: JSON.stringify({ kind: "Account", name: "Acct" }) } },
                { kind: 120, dir: "out", node: { id: OTHER, rev: 1, body: JSON.stringify({ kind: "Other" }) } }] })) });
      return j({ nodes: [] }) };
    let b = host.makeBrain(f, () => {});
    let r = await b.ask("own", { each: { pick: { account: { $first: { $ends: "@", kind: "Account" } }, plan: { $str: "@/body/plan" } }, hops: ["Account"] } });
    const nq = asked.filter((u) => u.startsWith("/v1/nodes?")).map((u) => new URL("http://h" + u).searchParams);
    ok("own: one row, keyed by the signed-in record, the account its hop names, a picked field", Array.isArray(r) && r.length === 1 && r[0].key === ME && r[0].account === ACCT && r[0].plan === "x", r);
    ok("own: it reads only the signed-in record's id, with the hop's kinds", nq.length === 1 && nq[0].get("ids") === ME && nq[0].get("ends_kinds") === "Account", asked);
    asked = []; b = host.makeBrain(f, () => {});
    r = await b.ask("own", { each: { pick: { x: { $str: "@/id" } } }, node: OTHER, key: OTHER });
    ok("own: an id in its args is never read", !asked.some((u) => u.indexOf(OTHER) >= 0) && r.length === 1 && r[0].key === ME, asked);
    whoNode = null; asked = []; b = host.makeBrain(f, () => {});
    r = await b.ask("own", { each: { pick: {} } });
    ok("own: nobody signed in (no record): no row, nothing read", Array.isArray(r) && r.length === 0 && !asked.some((u) => u.startsWith("/v1/nodes?")), r);
    whoNode = { id: ME, body: "{}" }; asked = []; b = host.makeBrain(f, () => {});
    r = await b.ask("own", { each: { pick: {}, hops: ["Bad kind", "Account"] } });
    const q2 = asked.filter((u) => u.startsWith("/v1/nodes?")).map((u) => new URL("http://h" + u).searchParams)[0];
    ok("own: a hop that is no kind name is left out", q2 && q2.get("ends_kinds") === "Account", asked);
  } catch (e) { console.log("FAIL threw", e && e.stack); fails++ }
  console.log(fails ? fails + " failed" : "linkquery all passed"); process.exit(fails ? 1 : 0);
})();
