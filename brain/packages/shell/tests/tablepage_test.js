// node brain/packages/shell/tests/tablepage_test.js · the People list and the sidebar, light and dark: (1) Settings one row at the
// sidebar's foot, its entries one press away, the person under it; a primitive's lists kept out of sight go to Settings' fold, and
// Spaces leads to the person's spaces; (2) the head: the title, the about line under it, the list's add at the right; (3) the card: the
// views as tabs with counts and New view on the same row, no search box; (4) rows: a face, the name, its sub under it, a company with its
// logo, a text time as its day (“11 Dec”); (5) “Loading more” with skeleton rows while the next page is read. SHOTS=<dir> also writes
// people-light.png and people-dark.png there. Needs Playwright's headless_shell, as listpage_test.js. People and companies are invented.
const fs = require("fs"), os = require("os"), path = require("path");
const { execFileSync } = require("child_process");
const CW = require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");
const { drawSidebar, partsIn } = require("../ui/sidebar.js");

const UI = path.resolve(__dirname, "../ui"), OPEN = path.resolve(__dirname, "../../../installer");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

// ── the sidebar, plain: no DOM ──
function fakeDoc() {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, createElementNS: function (ns, tag) { return node(tag) } };
}
// Settings' fold as its page's closed group holds it (the sidebar shows one row, never the list): the same node, taken in sight
function onPage(nav) { (function go(n) { if (/shell-settings-fold/.test(n.className || "")) n.hidden = false; (n.kids || []).forEach(go) })(nav); return nav }
function all(n, f, out) { out = out || []; if (n.hidden === true) return out; if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const text = function (n) { return all(n, function (x) { return x.textContent }).map(function (x) { return x.textContent }) };
const E = function (label, pkg, kind, under, x) { return Object.assign({ label: label, pin: "shown", package: pkg, kind: kind }, under ? { under: under } : {}, x || {}) };
// each Entry's under, rank and admin as the packages declare them
const entries = [
  { label: "Waiting", pin: "fixed", package: "Shell", list: "waiting", count: 2, under: "spaces" },
  E("Meetings", "Calls", "Meeting", "meetings", { rank: 10, layer: 3 }), E("Actions", "Calls", "ActionPoint", "crm", { rank: 20, layer: 3 }),
  E("People", "People", "Person", "crm", { rank: 30, layer: 2 }), E("Companies", "People", "Company", "crm", { rank: 40, layer: 2 }), E("Orders", "Shop", "Order", "crm", { rank: 45, layer: 4 }),
  E("Spaces", "Spaces", "Space", "spaces", { rank: 50, layer: 4 }), E("Pages", "Spaces", "Page", "spaces", { rank: 55, layer: 4, more: true }),
  E("Documents", "Documents", "Doc", "spaces", { rank: 60, layer: 2, more: true }), E("Older pages", "Documents", "Document", "spaces", { rank: 61, layer: 2, more: true }),
  E("Tasks", "Cards", "Task", "spaces", { layer: 2, more: true }), E("Questions", "Cards", "Question", "spaces", { layer: 2, more: true }),
  E("Wiki", "Wiki", "Article", "wiki", { rank: 51, layer: 2, more: true }), E("Categories", "Wiki", "Category", "wiki", { rank: 52, layer: 2, more: true }), E("Topics", "Calls", "Topic", "wiki", { rank: 65, layer: 3, more: true }),
  E("Agent jobs", "Jobs", "AgentJob", null, { admin: true, more: true }), E("Connections", "Connections", "Connection", null, { more: true }),
  { label: "Garden", pin: "pinned", id: "s1", kind: "Space" }, { label: "Indigo", pin: "pinned", id: "s2", kind: "Space" },
  { label: "Settings", pin: "fixed", package: "Shell", list: "settings", icon: "settings", last: true }];
const model = { pins: "p", groups: [], unpinned: [], hidden: [], entries: entries };
const href = function (e) { return "?l=" + e.package + ":" + (e.list || e.kind) };
{
  const nav = drawSidebar(fakeDoc(), model, { href: href, active: "People:Person" }), words = text(nav);
  const setLi = all(nav, function (x) { return /shell-settings-row( |$)/.test(x.className) })[0];
  ok("(1) Settings is one row: none of its entries in sight on People", setLi && ["Agent jobs", "Connections", "Older pages", "Tasks"].every(function (w) { return words.indexOf(w) < 0 }), words);
  ok("(1) Settings has no toggle: its link opens the page, which holds the rest", !!setLi && setLi.kids.every(function (k) { return k.className !== "shell-settings-toggle" }));
  const order = all(nav, function (x) { return /shell-(spacer|settings-row)( |$)/.test(x.className) }).map(function (x) { return x.className });
  ok("(1) a spacer, then Settings, last in the list (the foot)", order.join("|") === "shell-spacer|shell-entry shell-fixed shell-settings-row", order);
  const onSet = onPage(drawSidebar(fakeDoc(), model, { href: href, active: "Shell:settings" })), sw = text(onSet);
  ok("(1) Settings' own page opens its fold, under the row", sw.indexOf("Agent jobs") > sw.indexOf("Settings") && sw.indexOf("Connections") > sw.indexOf("Settings"), sw);
  const onAg = drawSidebar(fakeDoc(), model, { href: href, active: "Jobs:AgentJob" });
  const cur = all(onAg, function (x) { return x.attrs && x.attrs["aria-current"] === "page" });
  ok("(1) a page under Settings: Settings current, still one row", cur.some(function (x) { return /shell-settings-row/.test(x.className) }) && text(onAg).indexOf("Agent jobs") < 0, cur.map(function (x) { return x.className }));
  const prims = all(nav, function (x) { return /shell-prim( |$)/.test(x.className) });
  const lead = function (id) { const p = prims.filter(function (x) { return x.attrs["data-prim"] === id })[0]; return p && p.kids[0].attrs.href };
  ok("(1) Spaces leads to the person's spaces, not to a list kept out of sight (Older pages, Tasks)", lead("spaces") === "?l=Spaces:Space", lead("spaces"));
  ok("(1) CRM leads to People, Meetings to Meetings, Wiki to Wiki", lead("crm") === "?l=People:Person" && lead("meetings") === "?l=Calls:Meeting" && lead("wiki") === "?l=Wiki:Article", [lead("crm"), lead("meetings"), lead("wiki")]);
  ok("(1) all four lit: a primitive with entries is never dim", prims.every(function (p) { return !/shell-prim-empty/.test(p.kids[0].className) }), prims.map(function (p) { return p.kids[0].className }));
  const onSp = drawSidebar(fakeDoc(), model, { href: href, active: "Spaces:Space" }), spw = text(onSp);
  ok("(1) on Spaces: its fold is what is in sight (Waiting, Spaces); Older pages, Tasks, Questions are under Settings", spw.indexOf("Waiting") >= 0 && ["Older pages", "Tasks", "Questions", "Documents"].every(function (w) { return spw.indexOf(w) < 0 }), spw);
  const onSet2 = text(onPage(drawSidebar(fakeDoc(), model, { href: href, active: "Shell:settings" })));
  ok("(1) those lists are one press away, in Settings' fold", ["Older pages", "Tasks", "Questions", "Documents"].every(function (w) { return onSet2.indexOf(w) > onSet2.indexOf("Settings") }), onSet2);
  const onTasks = drawSidebar(fakeDoc(), model, { href: href, active: "Cards:Task" });
  ok("(1) on Tasks (moved to Settings): Settings is current, Spaces is not", all(onTasks, function (x) { return x.attrs && x.attrs["aria-current"] === "page" && (/shell-settings-row/.test(x.className) || x.attrs["data-prim"] === "spaces") }).map(function (x) { return x.attrs["data-prim"] || "settings" }).join() === "settings", null);
  const onWiki = text(drawSidebar(fakeDoc(), model, { href: href, active: "Wiki:Article" })), wikiSw = partsIn(model.entries, "wiki").map(function (e) { return e.label });
  ok("(1) a primitive whose lists are all out of sight keeps them, in its page's switch (Wiki: Wiki, Categories, Topics)", ["Wiki", "Categories", "Topics"].every(function (w) { return wikiSw.indexOf(w) >= 0 }), wikiSw);
  ok("(1) and the sidebar says none of them twice", ["Categories", "Topics"].every(function (w) { return onWiki.indexOf(w) < 0 }), onWiki);
}

// ── the list page, as host.listPage makes it ──
const columns = [{ key: "name", label: "Person", as: "ref" }, { key: "company", label: "Company", as: "text", refs: "Company" }, { key: "last_met", label: "Last talked", as: "text" }, { key: "open", label: "Open with them", as: "text" }];
const table = { sort: "-last_met", columns: columns, tabs: [{ label: "All", href: "?t=p", on: "on", count: "5" }, { label: "Large", href: "?t=p&l=1", count: "3" }, { label: "Nearby", href: "?t=p&l=2", count: "2" }] };
host.listRefsOf(table, { kind: "Person", list: "people", label: "People" });
ok("(2) the list's add: the Shell's word, then the first column's name, lower-cased", table.add === CW.LABELS.add_new + " person" && table.add === "Add person" && table.add_ref === "list:people", [table.add, table.add_ref]);
{ const t2 = { columns: [{ key: "name", label: "Name", as: "ref" }] }; host.listRefsOf(t2, { kind: "SavedList", list: "lists" });
  ok("(2) the add names the row's Type, never “Add name”", t2.add === "Add saved list", t2.add);
  const t3 = { columns: [{ key: "title", label: "Title", as: "ref" }] }; host.listRefsOf(t3, { list: "pages" });
  ok("(2) no Type: the first column's name", t3.add === "Add title", t3.add); }
const PEOPLE = [
  ["Cleo Sample", "Head of Planting", "Northgate Data", "2026-12-11T14:00:00Z", "Sends the list of plants", "https://example.invalid/t.png"],
  ["Ana Example", "Founder & CEO", "Example Ltd", "2026-12-11T10:00:00Z", "Sends three seed lists"],
  ["Ben Sample", "Sample GmbH", "Sample GmbH", "2026-11-27T15:00:00Z", "Shows the new label"],
  ["Eli Sample", "Wants a seed list for every bed", "Hazel Circle", "2026-11-23T10:00:00Z", "We send the price list"],
  ["Fay Sample", "Test & Company", "Test & Company", "2026-11-17T09:00:00Z", "Picks a seed size"]];
const rows = PEOPLE.map(function (p, i) { return Object.assign({ key: "0190aaaa-bbbb-7ccc-8ddd-00000000000" + i, name: p[0], shell_sub: p[1], shell_av: "round", company: p[2], last_met: p[3], open: p[4] }, p[5] ? { shell_img: p[5] } : {}) });
const pg = host.listPage("People", rows, table, null, "Everyone your calls and emails touched");
ok("(2) listPage puts the add on the frame's head, beside the about line", pg.page.p.add === "Add person" && pg.page.p.add_ref === "list:people" && pg.page.p.lede === "Everyone your calls and emails touched", pg.page.p);
const withCmd = host.listPage("Meetings", rows, Object.assign({}, table), { label: "Start a meeting", connection: "vexa-meetings", call: "bot.start" }, "x");
ok("(2) a list with its own press there (a command) gets no second one", !("add" in withCmd.page.p), withCmd.page.p);

function shell() {
  const roots = [process.env.PLAYWRIGHT_BROWSERS_PATH, path.join(os.homedir(), "Library/Caches/ms-playwright"), path.join(os.homedir(), ".cache/ms-playwright")].filter(Boolean);
  for (const r of roots) {
    if (!fs.existsSync(r)) continue;
    for (const d of fs.readdirSync(r).filter(function (x) { return x.indexOf("chromium_headless_shell") === 0 }).sort().reverse())
      for (const sub of fs.readdirSync(path.join(r, d))) { const bin = path.join(r, d, sub, "headless_shell"); if (fs.existsSync(bin)) return bin }
  }
  return null;
}
const contract = JSON.parse(execFileSync("python3", ["-c", [
  "import sys; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "p = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']",
  "print(p if isinstance(p, str) else p.decode())"].join("\n")], { cwd: OPEN, encoding: "utf8" }));
ok("(2) the frame declares add and add_ref", contract.components.frame && "add" in contract.components.frame.props && "add_ref" in contract.components.frame.props, contract.components.frame && Object.keys(contract.components.frame.props));
const bin = shell();
if (!bin) { ok("headless Chromium is here", false, "no Playwright headless_shell found: not run"); process.exit(1) }

const read = function (f) { return fs.readFileSync(path.join(UI, f), "utf8").replace(/<\/script/g, "<\\/script") };
const CHECK = function () {
  var q = function (s, r) { return (r || document).querySelector(s) }, cs = function (e, k) { return e ? getComputedStyle(e)[k] : null }, box = function (e) { return e ? e.getBoundingClientRect() : null };
  var o = {}, head = q(".shell-head"), t = q(".shell-head > .shell-title"), l = q(".shell-head > .shell-lede"), add = q(".shell-head > .shell-head-add");
  o.lede = t && l ? [Math.round(box(l).top - box(t).bottom), Math.round(box(l).left - box(t).left)] : null;
  o.add = add ? [add.textContent, add.getAttribute("data-ref"), Math.round(box(head).right - box(add).right), !!add.querySelector("svg")] : null;
  var card = q(".shell-list-card"), tabs = card && q(".shell-tabs", card), nv = tabs && q(".shell-newview", tabs);
  o.tabs = card ? [].map.call(card.querySelectorAll(".shell-tab"), function (a) { return a.textContent }) : null;
  o.nvRow = nv && tabs ? [nv.parentNode === tabs, Math.round(box(tabs).right - box(nv).right), cs(nv, "backgroundColor") !== cs(card, "backgroundColor")] : null;
  o.search = card ? card.querySelectorAll("input[type=search]").length : null;
  o.firstInCard = card ? (card.firstElementChild || {}).className : null;
  var tr = card && q("tbody tr", card), ref = tr && q("td.shell-grid-ref", tr);
  o.row = tr ? [Math.round(box(tr).height), !!q(".shell-avatar-x", ref), Math.round(box(q(".shell-avatar-x", ref)).width), q(".shell-cell-sub", ref) ? Math.round(box(q(".shell-cell-sub", ref)).top - box(q(".shell-cell-ref", ref)).bottom) : null] : null;
  o.days = card ? [].map.call(card.querySelectorAll("tbody td[data-key=last_met]"), function (td) { return td.textContent }) : null;
  o.faces = card ? card.querySelectorAll("td[data-key=company] .shell-avatar-x").length : null; o.links = card ? card.querySelectorAll("td[data-key=company] a").length : null;
  var sd = q(".shell-sidebar"), setLi = sd && q(".shell-settings-row", sd), foot = q(".shell-side-foot");
  o.settings = setLi ? [!!q(".shell-settings-fold[hidden]", setLi), Math.round(box(foot).top - box(setLi).bottom), sd.querySelectorAll(".shell-fold-item:not([hidden])").length] : null;
  o.more = (function () { var m = q(".shell-list-more"); return m ? [m.querySelectorAll(".shell-sk").length, (q(".shell-more-l", m) || {}).textContent, m.getAttribute("aria-busy"), !!card.contains(m)] : null })();
  o.bg = [cs(document.body, "backgroundColor"), cs(card, "backgroundColor"), cs(q(".shell-side-slot"), "backgroundColor")];
  o.err = window.__err || null;
  return o;
};
function run(w, h, dark, shot) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tablepage-")), file = path.join(dir, "p.html");
  const recs = {};   // the companies the cells name, each with its logo where it has one (an initials square where it has none)
  PEOPLE.forEach(function (p, i) { recs["0190cccc-bbbb-7ccc-8ddd-00000000000" + i] = { id: "0190cccc-bbbb-7ccc-8ddd-00000000000" + i, body: JSON.stringify({ kind: "Company", name: p[2] }) } });
  const brainJs = "{tool:function(){return Promise.reject(new Error('no'))},href:function(k){return '?o='+k},named:function(k,n){var id=null;Object.keys(R).forEach(function(x){if(JSON.parse(R[x].body).name===n)id=x});return Promise.resolve(id)}," +
    "faceOf:function(id){return Promise.resolve(R[id]?{url:null,square:true}:null)},byId:function(id){return Promise.resolve(R[id]||null)},ask:function(){return Promise.resolve(null)}," +
    "operator:function(){return Promise.resolve('op')},byKey:function(){return Promise.resolve(null)},whoami:function(){return Promise.resolve({caller:'me',groups:[]})}}";
  const html = "<!doctype html><html lang=en" + (dark ? " class=shell-dark" : "") + "><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'><title>People</title><style>" + CW.COLORS_CSS + read("shell.css") + "</style></head><body><div id=app></div>" +
    ["words", "when", "drawable", "board", "tally", "statements", "sentences", "boxes", "pages", "compose", "sidebar"].map(function (f) { return "<script>" + read(f + ".js") + "</script>" }).join("") +
    "<script>window.onerror=function(m){window.__err=String(m)};var R=" + JSON.stringify(recs) + ";var B=" + brainJs + ";" +
    "var f=shellFrame.mount(document,document.getElementById('app'),{brain:B,contract:" + JSON.stringify(contract) + ",model:" + JSON.stringify(Object.assign({}, model, { theme: dark ? "dark" : "light" })) +
    ",viewer:{name:'Tom'},active:'People:Person',words:" + JSON.stringify(CW.WORDS) + ",icons:" + JSON.stringify(CW.ICONS) + ",href:function(e){return '?l='+e.package}});" +
    "f.show(" + JSON.stringify(pg) + ",null,{label:'People',href:'?l=People',active:'People:Person'}).then(function(){" +
    // the next page's foot, as host.js more() draws it: the same function, over the drawn table
    "}).catch(function(e){window.__err=String(e&&e.stack||e)});" +
    "setTimeout(function(){var tb=document.querySelector('table.shell-grid tbody');if(tb){var bx=tb.parentNode.parentNode,end=shellCompose.moreFoot(document,tb.querySelector('tr'));" +
    "if(/shell-list-card/.test(bx.className))bx.appendChild(end);else bx.parentNode.insertBefore(end,bx.nextSibling)}else window.__err=(window.__err||'')+' no table: '+document.querySelector('.shell-app-content').textContent.slice(0,300)},1000);" +
    "setTimeout(function(){var o=(__CHECK__)();var s=document.createElement('pre');s.id='fit';s.style.display='none';s.textContent=JSON.stringify(o);document.body.appendChild(s)},1500)</script></body></html>";
  fs.writeFileSync(file, html.replace("__CHECK__", CHECK.toString()));
  const args = ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + w + "," + h, "--virtual-time-budget=3000"];
  const dom = execFileSync(bin, args.concat(["--dump-dom", "file://" + file]), { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 256 * 1024 * 1024 });
  if (shot) execFileSync(bin, args.concat(["--screenshot=" + shot, "file://" + file]), { stdio: "ignore" });
  fs.rmSync(dir, { recursive: true, force: true });
  const m = /<pre id="fit"[^>]*>([^<]*)<\/pre>/.exec(dom);
  return m ? JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")) : { err: "no result" };
}
const SHOTS = process.env.SHOTS || null;
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
[["light", false], ["dark", true]].forEach(function (x) {
  const o = run(1440, 900, x[1], SHOTS ? path.join(SHOTS, "people-" + x[0] + ".png") : null), k = x[0] + ": ";
  console.log(JSON.stringify(o));
  ok(k + "drawn, no error", !o.err && o.tabs, o.err);
  ok(k + "the palette: page, card and sidebar from the theme's tokens", x[1] ? o.bg[0] === "rgb(20, 20, 20)" && o.bg[1] === "rgb(27, 27, 27)" : o.bg[0] === "rgb(250, 250, 250)" && o.bg[1] === "rgb(255, 255, 255)", o.bg);
  ok(k + "(2) the about line under the title, aligned with it", o.lede && o.lede[0] >= 0 && o.lede[0] <= 12 && o.lede[1] === 0, o.lede);
  ok(k + "(2) “+ Add person” at the head's right, a ref for the agent", o.add && o.add[0] === "Add person" && o.add[1] === "@vexa/list:people/new" && o.add[2] <= 2 && o.add[3], o.add);
  ok(k + "(3) the views as tabs with counts", JSON.stringify(o.tabs) === '["All5","Large3","Nearby2"]', o.tabs);
  ok(k + "(3) New view on the tabs' row at its right, filled", o.nvRow && o.nvRow[0] && o.nvRow[1] <= 20 && o.nvRow[2], o.nvRow);
  ok(k + "(3) no search box in the card; the tabs lead it", o.search === 0 && /shell-tabs/.test(o.firstInCard || ""), [o.search, o.firstInCard]);
  ok(k + "(4) a row: a 32 px face, the sub under the name, 56 to 72 px high", o.row && o.row[1] && o.row[2] === 32 && o.row[3] !== null && o.row[3] >= 0 && o.row[3] <= 6 && o.row[0] >= 56 && o.row[0] <= 72, o.row);
  ok(k + "(4) a text time reads as its day: “11 Dec”, no time", o.days && o.days[0] === "11 Dec" && o.days.every(function (d) { return /^\d{1,2} [A-Z][a-z]{2}$/.test(d) }), o.days);
  ok(k + "(4) the company cell shows the company's face", o.faces === 5, o.faces);
  ok(k + "(5) “Loading more”: two skeleton rows and the words, in the card, aria-busy", o.more && o.more[0] === 2 && o.more[1] === "Loading more" && o.more[2] === "true" && o.more[3], o.more);
  ok(k + "(1) Settings one row at the foot, its fold shut, the person right under it", o.settings && o.settings[0] && o.settings[1] >= 0 && o.settings[1] <= 16, o.settings);
});
// a table's cell columns, each declared by a package, none named here
{ const T = "2026-12-11T10:00:00Z", U = "2026-12-12T09:00:00Z", V = "2026-11-27T09:00:00Z";
  const ln = (code, dir, id, body) => ({ kind: code, dir, node: { id, body: JSON.stringify(body) } });
  const ans = { nodes: [{ id: "p1", links: [
    ln(7, "in", "a1", { kind: "Act", text: "Sends the draft", status: "open", made_at: T }),
    ln(7, "in", "a2", { kind: "Act", text: "Old and done", status: "done", made_at: U }),
    ln(7, "in", "a3", { kind: "Act", status: "open", made_at: U }),
    ln(5, "out", "m1", { kind: "Meet", started_at: V }), ln(9, "in", "e1", { kind: "Mail", sent_at: U })] }] };
  const spec = host.linkedSpec({ linked: {
    open_with: { link: 7, dir: "in", kind: "Act", newest: "made_at", where: { status: ["open"] }, shows: "text" },
    last_talked: { via: [{ link: 5, dir: "out" }, { link: 9, dir: "in" }], kind: ["Meet", "Mail"], newest: { Meet: "started_at", Mail: "sent_at" } } } });
  ok("a linked column may be declared with shows", !!spec && !!spec.open_with && !!spec.last_talked, spec && Object.keys(spec));
  const v = spec ? host.linkedValues(spec, ans, ["p1"], "?")["p1"] : {};
  ok("shows: the newest linked record under the filter that has the words, its words", v.open_with === "Sends the draft", v.open_with);
  ok("via several links and kinds, each its own time field: the newest of all", v.last_talked === U, v.last_talked);
  ok("a spec whose kind has no time field is no spec", host.linkedSpec({ linked: { x: { via: [{ link: 5, dir: "out" }], kind: ["Meet", "Mail"], newest: { Meet: "started_at" } } } }) === null); }
{ const vs = host.declaredViews({ list_view: { views: [{ name: "All fields", columns: ["name", "title", "email"] }, { name: "" }, { name: "Open", where: { path: "record.stage", op: "eq", value: "open" }, order_by: "-last_met" }] } });
  ok("a Type's own views are tabs: named, v<n>, with columns, order and where", vs.length === 2 && vs[0].id === "v0" && vs[0].columns.length === 3 && vs[1].id === "v2" && vs[1].order === "-last_met" && !!vs[1].where, vs);
  const rt = host.route ? host.route("?t=Person&l=v0") : null;
  ok("its tab's link opens it", rt && rt.list === "v0" && /[?&]l=v0$/.test(host.href({ type: "Person", list: "v0" })), rt); }
{ const row = (b) => host.tableRow({ id: "r1", rev: 1, body: JSON.stringify(Object.assign({ kind: "Person", name: "Priya" }, b)) }, "Person", { fields: {} }, ["name"], { sub: [["title", "company"]] });
  ok("a sub of alternatives: the first with a value", row({ title: "CTO", company: "Larkfield" }).shell_sub === "CTO" && row({ company: "Larkfield" }).shell_sub === "Larkfield", [row({ title: "CTO", company: "Larkfield" }).shell_sub, row({ company: "Larkfield" }).shell_sub]); }
console.log(failed ? "tablepage FAILED " + failed : "tablepage all passed");
process.exit(failed ? 1 : 0);
