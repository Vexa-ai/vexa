/* node brain/packages/shell/tests/workspace_test.js · a workspace declared on a group: the group's
   body.shell = {brand, prims, top, packages, slug}, each optional. With no shell the sidebar is the one everyone has: no frame
   in the model, the Vexa mark and word, the primitives that hold a list. With one: the firm's logo and name, its primitives
   or its own top, only its packages' entries, Settings kept. Names here are the test's own (P1, Rec): the Shell names no package */
const { sidebar, drawSidebar, frameOf, topOn, packagesOn, packageSwitches, PINS_KEY } = require("../ui/sidebar.js");
const { LABELS } = require("./compiled.js");

let failed = 0;
function check(name, ok, why) { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : " " + JSON.stringify(why))); if (!ok) failed++; }

const OP = "op", ME = "me", PIC = "aaaaaaaa-0000-4000-8000-00000000abcd";
function installed(id, name, uses, entries, types) {
  return [{ id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: "everyone",
            sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
          { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } }];
}
const PACKAGES = [
  installed("i-base", "Base", {}, [], ["Installed"]),
  installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Waiting", reads: "waiting", fixed: true, under: "spaces" },
    { label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-p1", "P1", { Shell: "^1.0" }, [{ label: "Recs", kind: "Rec", icon: "meeting", under: "meetings", rank: 10 },
    { label: "Others", kind: "Other", icon: "people", under: "crm", rank: 20 }], ["Rec", "Other"]),
  installed("i-p2", "P2", { Shell: "^1.0" }, [{ label: "Asks", kind: "Ask", icon: "doc", under: "crm", rank: 30 }], ["Ask"]),
];
function world(groups, extra) {
  const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } } };
  PACKAGES.forEach(function (pair) { records["installed:" + pair[0].body.package] = pair[0]; records["release:" + pair[0].body.release] = pair[1] });
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: [], links: [] };
  return Object.assign({
    operator: async function () { return OP },
    byKey: async function (key) { return records[key] || null },
    byId: async function (id) { return Object.values(records).find(function (r) { return r.id === id }) || null },
    members: async function (id) { return id === "p" ? PACKAGES.map(function (pair) { return pair[0].id }) : [] },
    whoami: async function () { return { caller: ME, groups: groups } },
    own: async function (key) { return key === PINS_KEY ? pins : null },
    waiting: async function () { return null },   // not kept: Waiting is not listed, so Spaces has nothing under it
    shared: async function () { return null },
  }, extra || {});
}
const G = function (id, shell) { return { id: id, body: JSON.stringify(Object.assign({ kind: "Group", name: id }, shell === undefined ? {} : { shell: shell })) } };
function fakeDoc(search) {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, createElementNS: function (ns, tag) { return node(tag) }, defaultView: { location: { search: search || "" } } };
}
function all(n, f, out) { out = out || []; if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const href = function (e) { return e.pin === "shown" && e.kind ? "?t=" + e.kind + (e.stage ? "&st=" + e.stage : "") : e.list === "settings" ? "?p=settings" : null };
const prims = function (nav) { return all(nav, function (x) { return /(^| )shell-prim( |$)/.test(x.className) }) };
const words = function (n) { return all(n, function (x) { return x.textContent }).map(function (x) { return x.textContent }) };

(async function () {
  // ── frameOf: the group's body.shell, read and checked ────────────────────────────────────────────────────────────────
  check("frameOf: no shell, an empty one or one with nothing valid is no workspace",
        frameOf({ kind: "Group" }) === null && frameOf({ shell: {} }) === null && frameOf({ shell: { brand: { logo: PIC }, top: [{ t: "rec" }], prims: ["x"], packages: [1], subdomain: "-x" } }) === null);
  const f = frameOf(JSON.stringify({ shell: { brand: { name: " Firm & Co ", logo: PIC }, prims: ["wiki", "meetings", "nope"],
    top: [{ t: "Rec", st: "open", label: "Open" }, { t: "bad" }, { t: "Ask", st: "Bad" }, { t: "Other" }], packages: ["P1", "P1", 2], subdomain: "Firm" } }));
  check("frameOf: brand name trimmed, a bare picture id is its bytes here", f.brand.name === "Firm & Co" && f.brand.logo === "/v1/bytes/" + PIC, f.brand);
  check("frameOf: a logo that is no picture id here (another site's address too) is none", frameOf({ shell: { brand: { name: "N", logo: "javascript:alert(1)" } } }).brand.logo === null
        && frameOf({ shell: { brand: { name: "N", logo: "https://cdn.test/l.png" } } }).brand.logo === null);
  check("frameOf: prims only the Shell's own, in the Shell's order", JSON.stringify(f.prims) === '["meetings","wiki"]', f.prims);
  check("frameOf: top keeps the valid items in order, with their stage and label", JSON.stringify(f.top) === '[{"t":"Rec","st":"open","label":"Open"},{"t":"Other"}]', f.top);
  check("frameOf: packages each once, names only; subdomain (slug's old name) a DNS label, lower case", JSON.stringify(f.packages) === '["P1"]' && f.slug === "firm", f);
  check("frameOf: slug read ahead of subdomain; a reserved name is no slug", frameOf({ shell: { slug: "Larkfield", subdomain: "x" } }).slug === "larkfield"
        && frameOf({ shell: { slug: "admin" } }) === null && frameOf({ shell: { slug: "v1", brand: { name: "N" } } }).slug === null);

  // ── no shell: the sidebar everyone has ────────────────────────────────────────────────────────────────────────────────
  const plain = await sidebar(world([G("A")]));
  check("no shell: the model has no frame", !("frame" in plain), Object.keys(plain));
  const pn = drawSidebar(fakeDoc(), plain, { href: href, editable: true });
  check("no shell: the Vexa mark and the Shell's word", all(pn, function (x) { return x.tag === "svg" && x.attrs.class === "shell-brand-mark" }).length === 1
        && all(pn, function (x) { return x.className === "shell-brand-name" })[0].textContent === LABELS.brand && all(pn, function (x) { return x.tag === "img" }).length === 0);
  const pp = prims(pn).filter(function (li) { return !!li.attrs["data-prim"] });   // Home and Activity stand around them
  check("no shell: the primitives that hold a list, an empty one not drawn", pp.length === 2 && pp.map(function (li) { return li.attrs["data-prim"] }).join() === "meetings,crm"
        && all(pn, function (x) { return /shell-prim-empty/.test(x.className) }).length === 0, pp.map(function (li) { return li.attrs["data-prim"] }));
  const empty = await sidebar(world([G("A", {})]));
  check("an empty shell is no workspace: the same model as none", JSON.stringify(empty.entries) === JSON.stringify(plain.entries) && !("frame" in empty));

  // ── a workspace: brand, prims, packages ───────────────────────────────────────────────────────────────────────────────
  const ws = await sidebar(world([G("A"), G("B", { brand: { name: "Firm & Co", logo: PIC }, prims: ["meetings", "crm", "wiki"], packages: ["P1"] })],
    { own: async function () { return { id: "pins", rev: 1, body: {}, facts: [{ by: ME, body: { kind: "current_group", group: "B" } }], links: [] } } }));
  check("workspace: the current group's frame is in the model, its packages on (Base and the Shell always) and off",
        ws.frame && ws.frame.brand.name === "Firm & Co" && JSON.stringify(ws.frame.packages) === '["Base","P1","Shell"]' && JSON.stringify(ws.frame.off) === '["P2"]'
        && JSON.stringify(ws.frame.off_types) === '{"Ask":"P2"}', ws.frame);
  check("workspace packages: only its packages' entries, and Settings", ws.entries.map(function (e) { return e.label }).join() === "Recs,Others,Settings", ws.entries.map(function (e) { return e.label }));
  const wn = drawSidebar(fakeDoc(), ws, { href: href, editable: true });
  const img = all(wn, function (x) { return x.tag === "img" })[0];
  check("workspace brand: its logo as an img by its address, alt empty, no Vexa mark, its name", img && img.attrs.src === "/v1/bytes/" + PIC && img.attrs.alt === ""
        && all(wn, function (x) { return x.tag === "svg" && x.attrs.class === "shell-brand-mark" }).length === 0 && words(wn).indexOf("Firm & Co") >= 0 && words(wn).indexOf(LABELS.brand) < 0);
  const wp = prims(wn);
  check("workspace prims: only those named, an empty one not drawn (no muted row)", wp.map(function (li) { return li.attrs["data-prim"] }).join() === "meetings,crm"
        && all(wn, function (x) { return /shell-prim-empty/.test(x.className) }).length === 0, wp.map(function (li) { return li.attrs["data-prim"] }));

  // ── a workspace's own top ─────────────────────────────────────────────────────────────────────────────────────────────
  const tw = await sidebar(world([G("A", { top: [{ t: "Ask", label: "Questions" }, { t: "Rec", st: "open" }, { t: "Rec", st: "done", label: "Done" }, { t: "Missing" }] })]));
  check("top: each item its Entry's icon and label (or its own), a Type no Entry lists left out", tw.frame.top.map(function (x) { return x.label + "/" + x.icon }).join() === "Questions/doc,Recs/meeting,Done/meeting", tw.frame.top);
  const tn = drawSidebar(fakeDoc("?t=Rec&st=done"), tw, { href: href, editable: true, active: "P1:Rec" });
  const tp = prims(tn), as = tp.map(function (li) { return all(li, function (x) { return x.tag === "a" })[0] });
  check("top: exactly its items, in its order, each linking to its list and stage", tp.length === 3 && as.map(function (a) { return a.attrs.href }).join() === "?t=Ask,?t=Rec&st=open,?t=Rec&st=done"
        && all(tn, function (x) { return x.attrs && x.attrs["data-prim"] }).length === 0, as.map(function (a) { return a && a.attrs.href }));
  check("top: current is the item of the page's Type and stage", tp.map(function (li) { return li.attrs["aria-current"] || "" }).join() === ",,page", tp.map(function (li) { return li.attrs["aria-current"] }));
  check("top: no entry it does not name is drawn, Settings stays, no Hidden or Edit sidebar", words(tn).indexOf("Others") < 0 && words(tn).indexOf("Settings") >= 0
        && all(tn, function (x) { return /shell-hidden-menu|shell-edit-open/.test(x.className) }).length === 0, words(tn));
  check("topOn: one item of the active entry is current whatever the address; none active, none", topOn([{ key: "k" }], "k", fakeDoc("?st=x")).key === "k" && topOn([{ key: "k" }], "j", fakeDoc()) === null);

  // ── subdomain: the page's host picks a group's workspace, ahead of the current group ──────────────────────────────────
  const two = [G("A", { brand: { name: "Alpha" } }), G("B", { brand: { name: "Beta" }, slug: "beta" })];
  const at = async function (host) { global.location = host ? { hostname: host } : undefined; try { return await sidebar(world(two)) } finally { delete global.location } };
  check("slug: beta.localhost picks B's workspace; another host, or none, the current group's (A)",
        (await at("beta.localhost")).frame.brand.name === "Beta" && (await at("BETA.vexa.test")).frame.brand.name === "Beta"
        && (await at("other.localhost")).frame.brand.name === "Alpha" && (await at("localhost")).frame.brand.name === "Alpha" && (await at(null)).frame.brand.name === "Alpha");
  check("slug: an IP address is no label", (await at("10.0.0.1")).frame.brand.name === "Alpha");
  const same = [G("A"), G("P", { brand: { name: "First" }, slug: "larkfield" }), G("C", { brand: { name: "Second" }, subdomain: "larkfield" })];
  global.location = { hostname: "larkfield.localhost" };
  try { check("slug: two groups with one slug: the first of the viewer's groups", (await sidebar(world(same))).frame.brand.name === "First") } finally { delete global.location }
  // the order: the path's first segment, then ?ws=, then the host, then the tab's last pick (sessionStorage)
  const three = [G("A", { brand: { name: "Alpha" } }), G("B", { brand: { name: "Beta" }, slug: "beta" }), G("C", { brand: { name: "Gamma" }, slug: "gamma" })];
  const kept = {}; global.sessionStorage = { getItem: function (k) { return k in kept ? kept[k] : null }, setItem: function (k, v) { kept[k] = String(v) } };
  const on = async function (loc) { global.location = loc; try { return (await sidebar(world(three))).frame.brand.name } finally { delete global.location } };
  check("slug: the path's first segment picks it, ahead of ?ws and the host", await on({ hostname: "gamma.localhost", pathname: "/beta", search: "?ws=gamma" }) === "Beta");
  check("slug: ?ws= picks it, ahead of the host", await on({ hostname: "beta.localhost", pathname: "/", search: "?t=Rec&ws=gamma" }) === "Gamma");
  check("slug: the tab keeps its pick: a later link with none stays there", kept["shell:ws"] === "gamma" && await on({ hostname: "brain.vexa.test", pathname: "/", search: "?t=Rec" }) === "Gamma");
  delete kept["shell:ws"];
  check("slug: a reserved name in the path is no slug (/v1, /panel, /fx)", await on({ hostname: "localhost", pathname: "/v1/x", search: "" }) === "Alpha"
        && await on({ hostname: "localhost", pathname: "/panel", search: "" }) === "Alpha" && kept["shell:ws"] === undefined);
  check("slug: no group has it: the current group's, nothing kept", await on({ hostname: "localhost", pathname: "/nobody", search: "?ws=nobody" }) === "Alpha" && kept["shell:ws"] === undefined);
  delete global.sessionStorage;

  // ── the tablet rail: the workspace's mark, or its initial; none without a brand ─────────────────────────────────
  const railOf = function (n) { return all(n, function (x) { return x.className === "shell-brand-rail" })[0] || null };
  const rl = railOf(wn), rimg = rl && all(rl, function (x) { return x.tag === "img" })[0];
  check("rail: a workspace brand's logo, its name as tooltip and alt", rl && rl.attrs.title === "Firm & Co" && rimg && rimg.attrs.src === "/v1/bytes/" + PIC && rimg.attrs.alt === "Firm & Co", rl);
  const ri = railOf(drawSidebar(fakeDoc(), await sidebar(world([G("A", { brand: { name: "écru Garden" } })])), { href: href }));
  const sq = ri && all(ri, function (x) { return /shell-brand-initial/.test(x.className) })[0];
  check("rail: no logo, the name's first letter on a square", sq && sq.textContent === "\u00c9" && sq.attrs["aria-label"] === "écru Garden" && ri.attrs.title === "écru Garden", ri);
  check("rail: no workspace brand, nothing drawn (the rail as it always was)", railOf(pn) === null && railOf(tn) === null);

  // ── package switches: the group's workspace_packages facts, newest first as the core lists them ───────────────────────
  const fact = function (b) { return { body: Object.assign({ kind: "workspace_packages" }, b) } };
  const names = ["Base", "Shell", "P1", "P2"], always = ["Base", "Shell"];
  check("packagesOn: no start and no facts, every package on", JSON.stringify(packagesOn(names, null, [], always)) === '{"on":["Base","Shell","P1","P2"],"off":[]}');
  check("packagesOn: oldest first: only, then off; on adds; Base and Shell stay on whatever is said",
        JSON.stringify(packagesOn(names, null, [fact({ on: ["P1"] }), fact({ off: ["P2", "Shell"] }), fact({ only: ["P2"] })], always)) === '{"on":["Base","Shell","P1"],"off":["P2"]}'
        && JSON.stringify(packagesOn(names, ["P1"], [fact({ on: ["P2"] }), { body: { kind: "other", off: ["P2"] } }], always).on) === '["Base","Shell","P1","P2"]');
  const factsFor = function (fs) { return { workspaceFacts: async function (id) { return id === "A" ? fs : [] } } };
  const sw = await sidebar(world([G("A")], factsFor([fact({ off: ["P2"] })])));
  check("switches alone make a workspace: its off package's entries go, no brand of its own (the Vexa mark stays)",
        sw.frame && sw.frame.brand === null && JSON.stringify(sw.frame.off) === '["P2"]' && sw.entries.map(function (e) { return e.label }).indexOf("Asks") < 0
        && all(drawSidebar(fakeDoc(), sw, { href: href }), function (x) { return x.tag === "svg" && x.attrs.class === "shell-brand-mark" }).length === 1, sw.frame);
  const none = await sidebar(world([G("A")], factsFor([])));
  check("no shell and no switch: the model as for everyone (no frame, the same entries)", !("frame" in none) && JSON.stringify(none) === JSON.stringify(plain), Object.keys(none));
  const swb = world([G("A"), G("B", { packages: ["P1"] })], factsFor([]));
  swb.workspaceFacts = async function (id) { return id === "B" ? [fact({ on: ["P2"] })] : [] };
  const st = await packageSwitches(swb, "B");
  check("packageSwitches: a group's packages, those on (its shell.packages, then its facts), those never off",
        JSON.stringify(st) === '{"names":["Base","P1","P2","Shell"],"on":["Base","P1","P2","Shell"],"always":["Base","Shell"]}', st);

  console.log(failed ? failed + " failed" : "workspace all passed"); process.exitCode = failed ? 1 : 0;
})().catch(function (e) { console.error(e); process.exitCode = 1 });
