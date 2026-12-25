/* node brain/packages/shell/tests/faces_test.js · faces: one service, many faces, chosen by the address. A face is the catalog's
   data ({brand, prims?, top?, packages?} by its slug), picked by /<slug>, ?ws=<slug> or the tab's last pick, for whoever is signed
   in, in a group or not. It changes the brand, the prims or top and whose packages are drawn, nothing else: the same reads (no
   sight given or taken), the same entries and links (no press changed), and the signed-in account stays in the frame. A slug no
   face has, a reserved one, the host's label alone, or no slug: the Shell as it was. */
const fs = require("fs"), path = require("path");
const CW = require("./compiled.js");
const { sidebar, drawSidebar, frameOf, faceFor, mount, PINS_KEY } = require("../ui/sidebar.js");
const catalog = require("../ui/catalog.js");
const { LABELS } = CW;

let failed = 0;
const sorted = function (v) { return Array.isArray(v) ? v.map(sorted) : v && typeof v === "object" ? Object.keys(v).sort().reduce(function (o, k) { o[k] = sorted(v[k]); return o }, {}) : v };
function check(name, ok, why) { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : " " + JSON.stringify(why))); if (!ok) failed++; }

// ── the world: test packages named as the installed ones are, so the catalog's demo face draws here ───────────────────
const OP = "op", ME = "me", PIC = "0a1b2c3d-0000-4000-8000-00000000abcd";
function installed(id, name, uses, entries, types) {
  return [{ id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: "everyone",
            sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
          { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } }];
}
const PACKAGES = [
  installed("i-base", "Base", {}, [], ["Installed"]),
  installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Waiting", reads: "waiting", fixed: true, under: "spaces" },
    { label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-people", "People", { Shell: "^1.0" }, [{ label: "People", kind: "Person", icon: "people", under: "crm", rank: 30 },
    { label: "Companies", kind: "Company", icon: "org", under: "crm", rank: 40 }], ["Person", "Company"]),
  installed("i-calls", "Calls", { Shell: "^1.0", People: "^1.0" }, [{ label: "Meetings", kind: "Meeting", icon: "meeting", under: "meetings", rank: 10 },
    { label: "Actions", kind: "ActionPoint", icon: "doc", under: "crm", rank: 20 }], ["Meeting", "ActionPoint"]),
  installed("i-meetings", "Meetings", { Shell: "^1.0", Calls: "^1.0" }, [], ["VexaBot"]),
  installed("i-notes", "Notes", { Shell: "^1.0", Calls: "^1.0" }, [{ label: "Notes", kind: "Note", icon: "doc", under: "crm", rank: 45 }], ["Note"]),
  installed("i-spaces", "Spaces", { Shell: "^1.0" }, [{ label: "Spaces", kind: "Space", icon: "folder", under: "spaces", rank: 50 }], ["Space"]),
  installed("i-wiki", "Wiki", { Shell: "^1.0" }, [{ label: "Wiki", kind: "Article", icon: "doc", under: "wiki", rank: 51 }], ["Article"]),
];
function world(groups, log) {
  const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } } };
  PACKAGES.forEach(function (pair) { records["installed:" + pair[0].body.package] = pair[0]; records["release:" + pair[0].body.release] = pair[1] });
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: [], links: [] };
  const b = {
    operator: async function () { return OP },
    byKey: async function (key) { return records[key] || null },
    byId: async function (id) { return Object.values(records).find(function (r) { return r.id === id }) || null },
    members: async function (id) { return id === "p" ? PACKAGES.map(function (pair) { return pair[0].id }) : [] },
    whoami: async function () { return { caller: ME, groups: groups } },
    own: async function (key) { return key === PINS_KEY ? pins : null },
    waiting: async function () { return null },
    shared: async function () { return null },
    workspaceFacts: async function () { return [] },
  };
  if (log) Object.keys(b).forEach(function (k) { const f = b[k]; b[k] = function () { log.push(k + JSON.stringify([].slice.call(arguments))); return f.apply(null, arguments) } });
  return b;
}
const G = function (id, shell) { return { id: id, body: JSON.stringify(Object.assign({ kind: "Group", name: id }, shell === undefined ? {} : { shell: shell })) } };
function fakeDoc() {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, createElementNS: function (ns, tag) { return node(tag) }, defaultView: { location: { search: "" } } };
}
function all(n, f, out) { out = out || []; if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const href = function (e) { return e.pin === "shown" && e.kind ? "?t=" + e.kind : e.list === "settings" ? "?p=settings" : null };
const labels = function (m) { return m.entries.map(function (e) { return e.label }).join() };
const kept = {};
global.sessionStorage = { getItem: function (k) { return k in kept ? kept[k] : null }, setItem: function (k, v) { kept[k] = String(v) } };
async function at(loc, groups, log) {
  if (loc) global.location = Object.assign({ hostname: "brain.vexa.test", pathname: "/", search: "" }, loc); else delete global.location;
  try { return await sidebar(world(groups || [], log)) } finally { delete global.location }
}

(async function () {
  // ── the catalog's faces part: data only, each entry fits, read through face() ───────────────────────────────────────
  const F = JSON.parse(fs.readFileSync(path.join(__dirname, "../view.catalog.json"), "utf8")).parts.faces;
  check("catalog v20 has a faces part, shipped to the browser", catalog.version >= 20 && catalog.parts.indexOf("faces") >= 0, catalog.parts);
  check("every face in the catalog fits its schema (exactly brand, prims?, top?, packages?) and is data only",
        catalog.misfit("faces", sorted(F["const"])) === null && Object.keys(F["const"]).every(function (k) { return catalog.face(k) !== null }), catalog.misfit("faces", sorted(F["const"])));
  check("the one shipped face is the invented demo", JSON.stringify(Object.keys(F["const"])) === '["demo"]', Object.keys(F["const"]));
  const d0 = catalog.face("demo"); d0.brand.name = "changed";
  check("face(): a copy each time, never the catalog's own object", catalog.face("demo").brand.name === "Sample partner");
  check("face(): no entry, a keyword of the part, or no string: none", catalog.face("nobody") === null && catalog.face("$defs") === null && catalog.face("type") === null
        && catalog.face("__proto__") === null && catalog.face("constructor") === null && catalog.face(null) === null);
  { // an entry that does not fit is none: a copy of catalog.js with two bad faces beside demo
    const src = fs.readFileSync(path.join(__dirname, "../ui/catalog.js"), "utf8").replace('"const":{"demo":',
      '"const":{"far":{"brand":{"name":"F","logo":"https://cdn.test/l.svg"}},"odd":{"brand":{"name":"O"},"extra":1},"html":{"brand":{"name":"<img src=x>"}},"demo":');
    const m = { exports: {} }; new Function("module", "exports", src)(m, m.exports);
    check("face(): another site's logo, a key it may not hold, or markup: none; demo still read", m.exports.face("far") === null && m.exports.face("odd") === null
          && m.exports.face("html") === null && m.exports.face("demo").brand.name === "Sample partner");
  }

  // ── faceFor: the engine's one reader ─────────────────────────────────────────────────────────────────────────────────
  const df = faceFor("demo");
  check("faceFor: the face as a frame (brand, prims in the Shell's order, packages, its slug)", df && df.brand.name === "Sample partner" && df.brand.logo === null
        && JSON.stringify(df.prims) === '["meetings","crm"]' && JSON.stringify(df.packages) === '["Meetings","Calls","People"]' && df.top === null && df.slug === "demo", df);
  check("faceFor: case is not a name (DEMO is demo)", faceFor(" DEMO ").slug === "demo");
  check("faceFor: unknown, reserved or no slug: none", faceFor("nobody") === null && faceFor("faces") === null && faceFor("v1") === null && faceFor("") === null && faceFor(undefined) === null);
  check("a logo: a file this Shell serves (/faces/<name>.svg) or a picture here; nothing else",
        frameOf({ shell: { brand: { name: "N", logo: "/faces/demo.svg" } } }).brand.logo === "/faces/demo.svg"
        && frameOf({ shell: { brand: { name: "N", logo: PIC } } }).brand.logo === "/v1/bytes/" + PIC
        && ["/faces/../x.svg", "/faces/x.png", "//faces/x.svg", "https://x.test/faces/x.svg", "/shell.css", "javascript:x"].every(function (l) {
             return frameOf({ shell: { brand: { name: "N", logo: l } } }).brand.logo === null }));

  // ── no face: the Shell as it was ──────────────────────────────────────────────────────────────────────────────────────
  const plain = await at(null, []);
  check("no face, no group shell: no frame in the model (the Shell as it was)", !("frame" in plain), Object.keys(plain));
  check("no face: every package's entries", labels(plain) === "Meetings,Actions,People,Companies,Notes,Spaces,Wiki,Settings", labels(plain));

  // ── a face applies to a viewer in no group ────────────────────────────────────────────────────────────────────────────
  const fm = await at({ pathname: "/demo" }, []);
  check("/demo, a viewer in no group: the face's brand, prims and packages", fm.frame && fm.frame.brand.name === "Sample partner" && JSON.stringify(fm.frame.prims) === '["meetings","crm"]'
        && JSON.stringify(fm.frame.packages) === '["Base","Calls","Meetings","People","Shell"]' && JSON.stringify(fm.frame.off) === '["Notes","Spaces","Wiki"]', fm.frame);
  check("the face's packages only: Meetings and People's lists, no Notes, Spaces or Wiki", labels(fm) === "Meetings,Actions,People,Companies,Settings", labels(fm));
  check("a page of a package the face leaves out says so (off_types)", JSON.stringify(sorted(fm.frame.off_types)) === '{"Article":"Wiki","Note":"Notes","Space":"Spaces"}', fm.frame.off_types);
  check("the tab keeps the face", kept["shell:ws"] === "demo");
  check("a later link with no slug stays on the face (the tab's pick)", (await at({ pathname: "/", search: "?t=Meeting" }, [])).frame.brand.name === "Sample partner");
  delete kept["shell:ws"];
  check("?ws=demo picks it too", (await at({ search: "?t=Meeting&ws=demo" }, [])).frame.brand.name === "Sample partner");
  delete kept["shell:ws"];
  const nav = drawSidebar(fakeDoc(), fm, { href: href, editable: true });
  check("drawn: the face's name, no Vexa mark, only its prims", all(nav, function (x) { return x.className === "shell-brand-name" })[0].textContent === "Sample partner"
        && all(nav, function (x) { return x.tag === "svg" && x.attrs.class === "shell-brand-mark" }).length === 0
        && all(nav, function (x) { return /(^| )shell-prim( |$)/.test(x.className) }).map(function (li) { return li.attrs["data-prim"] }).join() === "meetings,crm");
  const rail = all(nav, function (x) { return x.className === "shell-brand-rail" })[0], sq = rail && all(rail, function (x) { return /shell-brand-initial/.test(x.className) })[0];
  check("no logo: its initial on a square in the rail", sq && sq.textContent === "S" && rail.attrs.title === "Sample partner", rail);

  // ── a URL picks only a face the catalog has, or one of the viewer's own groups ─────────────────
  check("an unknown slug: no face, the model exactly as with none", JSON.stringify(await at({ pathname: "/nobody", search: "?ws=nobody" }, [])) === JSON.stringify(plain) && !("shell:ws" in kept));
  check("a reserved slug: no face, the model exactly as with none", JSON.stringify(await at({ pathname: "/faces" }, [])) === JSON.stringify(plain)
        && JSON.stringify(await at({ pathname: "/v1", search: "?ws=admin" }, [])) === JSON.stringify(plain) && !("shell:ws" in kept));
  check("the host's label alone never picks a face", JSON.stringify(await at({ hostname: "demo.localhost" }, [])) === JSON.stringify(plain));
  const theirs = [G("A")];   // someone else's group has slug beta: the viewer is not in it
  check("another's group's slug picks nothing for this viewer", !("frame" in (await at({ pathname: "/beta" }, theirs))));
  const mine = [G("A"), G("B", { brand: { name: "Beta" }, slug: "beta" }), G("P", { brand: { name: "Partner" }, slug: "demo" })];
  check("the viewer's own group's slug still picks its workspace when no face has that slug", (await at({ pathname: "/beta" }, mine)).frame.brand.name === "Beta");
  delete kept["shell:ws"];
  check("a face ahead of a group for one slug", (await at({ pathname: "/demo" }, mine)).frame.brand.name === "Sample partner");
  delete kept["shell:ws"];
  check("the address's order holds across faces and groups: the path, then ?ws", (await at({ pathname: "/beta", search: "?ws=demo" }, mine)).frame.brand.name === "Beta"
        && (await at({ pathname: "/", search: "?ws=demo" }, mine)).frame.brand.name === "Sample partner");
  delete kept["shell:ws"];

  // ── a view only: never sight, never a press ────────────────────────────────────────────────────
  const logPlain = [], logFace = [];
  await at(null, [G("A")], logPlain); await at({ pathname: "/demo" }, [G("A")], logFace); delete kept["shell:ws"];
  check("never sight: the face reads exactly what the Shell reads without it, and nothing of a group's",
        JSON.stringify(logFace.filter(function (x) { return x.indexOf("workspaceFacts") !== 0 }).sort()) === JSON.stringify(logPlain.filter(function (x) { return x.indexOf("workspaceFacts") !== 0 }).sort())
        && logFace.filter(function (x) { return x.indexOf("workspaceFacts") === 0 }).length === 0, [logPlain, logFace]);
  const rest = function (m) { const o = Object.assign({}, m); delete o.frame; delete o.entries; delete o.ordered; delete o.unpinned; delete o.reach; return JSON.stringify(o) };   // reach: the packages in view, as entries
  check("never a press: the account's pins, groups, theme, use and Types as without the face", rest(fm) === rest(plain), [rest(fm), rest(plain)]);
  const same = function (e) { const o = Object.assign({}, e); delete o.at; return JSON.stringify(o) };   // at: its place among those drawn, nothing more
  const byKey = {}; plain.entries.forEach(function (e) { byKey[e.label] = same(e) });
  check("never a press: each entry the face draws is the same entry, with the same list and link", fm.entries.every(function (e) { return byKey[e.label] === same(e) && href(e) === href(JSON.parse(byKey[e.label])) }),
        fm.entries.filter(function (e) { return byKey[e.label] !== same(e) }));

  // ── the signed-in account stays in the frame ───────────────────────────────────────────────────
  const shown = await mounted(fm, { id: "me", name: "Ana Example", picture: "/v1/bytes/" + PIC });
  check("with a face, the frame still names the signed-in account, with its avatar", shown.viewer === "Ana Example" && shown.avatar === "A" && shown.pic === "/v1/bytes/" + PIC
        && shown.brand === "Sample partner", shown);
  const shownPlain = await mounted(plain, { id: "me", name: "Ana Example" });
  check("and as without one", shownPlain.viewer === "Ana Example" && shownPlain.avatar === "A" && shownPlain.brand === LABELS.brand, shownPlain);

  console.log(failed ? failed + " failed" : "faces all passed"); process.exitCode = failed ? 1 : 0;
})().catch(function (e) { console.error(e); process.exitCode = 1 });

// the frame as mount draws it (the “me” row is mount's, not drawSidebar's), over a small DOM of its own
async function mounted(model, viewer) {
  function El(tag) {
    const e = { tagName: String(tag).toUpperCase(), childNodes: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, style: {}, hidden: false, dataset: {},
      get children() { return this.childNodes }, get firstChild() { return this.childNodes[0] || null },
      get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null },
      get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
      get classList() { const s = this; return { add: (...c) => c.forEach((x) => s.cls.add(x)), remove: (...c) => c.forEach((x) => s.cls.delete(x)),
        toggle: (c, on) => { if (on === undefined ? !s.cls.has(c) : on) s.cls.add(c); else s.cls.delete(c) }, contains: (c) => s.cls.has(c) } },
      _text: "", get textContent() { return this._text + this.childNodes.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.childNodes = [] },
      setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
      appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c },
      insertBefore(c, r) { if (!r) return this.appendChild(c); if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.splice(this.childNodes.indexOf(r), 0, c); return c },
      replaceChild(c, o) { this.insertBefore(c, o); this.removeChild(o); return o },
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
  const root = El("div");
  mount(doc, root, { brain: {}, contract: {}, model: model, viewer: viewer, words: CW.WORDS, icons: CW.ICONS, write: () => Promise.resolve() });
  for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
  const find = (f, n, out = []) => { n = n || root; if (f(n)) out.push(n); n.childNodes.forEach((k) => find(f, k, out)); return out };
  const one = (c) => find((x) => x.cls.has(c))[0] || null;
  const av = one("shell-avatar"), img = av && find((x) => x.tagName === "IMG", av)[0];
  return { viewer: one("shell-viewer") && one("shell-viewer").textContent, avatar: av && av._text, pic: img ? img.getAttribute("src") : null,
           brand: one("shell-brand-name") && one("shell-brand-name").textContent };
}
