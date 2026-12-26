// node brain/packages/shell/tests/sidebar_mock_test.js · the sidebar's four groups: Meetings, CRM, Spaces, Wiki on top with their glyphs; every
// package entry folds under the one its Entry's under names, else under Settings, never by a branch on a name; Pinned with an unpin press;
// a spacer; Settings; the “me” row's name
const fs = require("fs"), path = require("path");
require("./compiled.js");
const { LABELS, MISSING } = require("./compiled.js");
const { drawSidebar, foldOf, partsIn, PRIMS, meName } = require("../ui/sidebar.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
function fakeDoc() {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, createElementNS: function (ns, tag) { return node(tag) } };
}
// Settings' fold as its page's closed group holds it (the sidebar shows one row, never the list): the same node, taken in sight
function onPage(nav) { (function go(n) { if (/shell-settings-fold/.test(n.className || "")) n.hidden = false; (n.kids || []).forEach(go) })(nav); return nav }
function all(n, f, out) { out = out || []; if (n.hidden === true) return out;   // out of sight (a shut fold: Settings)
  if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const text = function (n) { return all(n, function (x) { return x.textContent }).map(function (x) { return x.textContent }) };
const E = function (label, pkg, kind, under, more) { return Object.assign({ label: label, pin: "shown", package: pkg, kind: kind }, under ? { under: under } : {}, more || {}) };
// each entry's under is its own package's word (its Entry's under = "..."), as readInstalled carries it; the Shell names none
const model = { entries: [
  { label: "Waiting", pin: "fixed", package: "Shell", list: "waiting", count: 2, under: "spaces" },
  E("Meetings", "Calls", "Meeting", "meetings"), E("Actions", "Calls", "ActionPoint", "crm"), E("People", "People", "Person", "crm"), E("Companies", "People", "Company", "crm"),
  E("Orders", "Shop", "Order", "crm"), E("Letters", "Letters", "Letter", "crm"), E("Notes", "Notes", "Note", "crm"), E("Spaces", "Spaces", "Space", "spaces"),
  E("Wiki", "Wiki", "Article", "wiki"), E("Topics", "Calls", "Topic", "wiki"), E("Agents", "Agents", "Session", null, { admin: true }), E("Data", "Connections", "Connection"),
  { label: "Launch", pin: "pinned", id: "p1", kind: "Space" },
  { label: "Settings", pin: "fixed", package: "Shell", list: "settings", last: true } ] };
const href = function (e) { return "?l=" + e.package + ":" + (e.list || e.kind) };

const nav = drawSidebar(fakeDoc(), model, { href: href });
const prims = all(nav, function (x) { return x.className === "ni shell-prim" && !!x.attrs["data-prim"] });   // Home and Activity stand around them
ok("four primitives, in their order", prims.map(function (p) { return p.attrs["data-prim"] }).join() === "meetings,crm,spaces,wiki", prims.map(function (p) { return p.attrs["data-prim"] }));
ok("their words come from ShellWords", prims.map(function (p) { return text(p).join("") }).join() === [LABELS.prim_meetings, LABELS.prim_crm, LABELS.prim_spaces, LABELS.prim_wiki].join());
ok("their glyphs: video, people, folder, doc", PRIMS.map(function (p) { return p.icon }).join() === "meeting,people,folder,doc");
const icons = require("./compiled.js").ICONS || null;
ok("the people and folder glyphs ship in ui/icons", ["people", "folder", "meeting", "doc"].every(function (n) { return fs.existsSync(path.join(__dirname, "../ui/icons/" + n + ".svg")) }));
ok("a primitive links to its first entry", prims[0].kids[0].attrs.href === "?l=Calls:Meeting" && prims[1].kids[0].attrs.href === "?l=Calls:ActionPoint", prims.map(function (p) { return p.kids[0].attrs.href }));
ok("fold by under: People, Companies, Orders, Actions, Letters, Notes under the people group",
   ["People", "Companies", "Orders", "Actions", "Letters", "Notes"].every(function (l) { return foldOf(model.entries.filter(function (e) { return e.label === l })[0]) === "crm" }));
ok("fold by under: Topics under Wiki", foldOf(model.entries.filter(function (e) { return e.label === "Topics" })[0]) === "wiki");
ok("an entry with no under, or one the Shell does not draw, folds under Settings", foldOf(E("X", "Nobody", "Thing")) === "settings" &&
   foldOf(E("Y", "Nobody", "Thing", "elsewhere")) === "settings" && foldOf(model.entries[11]) === "settings");
ok("foldOf reads under alone: the same package and kind fold by their word", foldOf(E("M", "Calls", "Meeting")) === "settings" && foldOf(E("M", "Calls", "Meeting", "wiki")) === "wiki");
ok("pins and Settings itself fold nowhere", foldOf(model.entries[13]) === null && foldOf(model.entries[14]) === null);
const src = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
const drawCode = src.slice(src.indexOf("function drawSidebar"), src.indexOf("function meName"));
ok("no branch on a package or Type name in the drawing code", !/===\s*"(Calls|People|CRM|Wiki|Spaces|Meeting|Person|Deal|Article)"/.test(drawCode));
ok("no fold table in the Shell", !/const FOLD\b/.test(src));
ok("folded entries are out of sight while their primitive is not current", text(nav).indexOf("Companies") < 0 && text(nav).indexOf("Agents") < 0, text(nav));

const onCo = drawSidebar(fakeDoc(), model, { href: href, active: "People:Company" });
const cur = all(onCo, function (x) { return x.attrs && x.attrs["aria-current"] === "page" });
ok("the current page's primitive is current (its --fill), and one row: its lists are the switch on its page", cur.length === 1 && cur[0].attrs["data-prim"] === "crm" && text(onCo).indexOf("Companies") < 0, cur.map(function (c) { return c.attrs }));
ok("the switch holds every list in sight under the primitive", partsIn(model.entries, "crm").map(function (e) { return e.label }).join() === "Actions,People,Companies,Orders,Letters,Notes");
{ const w = [E("Wiki", "Wiki", "Article", "wiki", { more: true }), E("Topics", "Calls", "Topic", "wiki", { more: true })];
  ok("all of them out of sight (Wiki's, ranked past 50): the switch holds all, none is lost", partsIn(w, "wiki").length === 2);
  ok("one out of sight beside two in sight is left to All data", partsIn(model.entries.concat([E("Rules", "Notes", "Rule", "crm", { more: true })]), "crm").length === 6);
  ok("one list alone needs no switch", partsIn(model.entries, "meetings").length === 0); }
{ const onW = drawSidebar(fakeDoc(), model, { href: href, active: "Shell:waiting" });
  ok("what no switch holds stays under its row (Waiting, Spaces)", text(onW).indexOf("Waiting") >= 0); }
const onAg = text(drawSidebar(fakeDoc(), model, { href: href, active: "Agents:Session" }));
// on a page folded under Settings, Settings is current but stays one row; its own page opens the fold
const agNav = drawSidebar(fakeDoc(), model, { href: href, active: "Agents:Session" }), setLi = all(agNav, function (x) { return /shell-settings-row( |$)/.test(x.className) })[0];
ok("a page folded under Settings: Settings current, its fold shut (one row)", onAg.indexOf("Agents") < 0 && setLi && setLi.attrs["aria-current"] === "page", onAg);
const onS = text(onPage(drawSidebar(fakeDoc(), model, { href: href, active: "Shell:settings" })));
ok("Settings' own page: still one row in the sidebar, no list under it", text(drawSidebar(fakeDoc(), model, Object.assign({ href: href }, { active: "Shell:settings" }))).indexOf("Agents") < 0);
ok("the page's group lists what the sidebar does not", onS.indexOf("Agents") > onS.indexOf("Settings"), onS);

const list = all(nav, function (x) { return x.className === "shell-entries" })[0];
const order = list.kids.map(function (k) { return k.className });
ok("below the four: Pinned heading, the pins, a spacer, Settings", order.join("|") === "shell-section-label shell-pinned-label|shell-entry shell-pinned|shell-spacer|shell-entry shell-fixed shell-settings-row", order);
const unpin = all(nav, function (x) { return x.className === "shell-unpin" });
ok("a pin has an unpin press, named Unpin, drawn (no text glyph)", unpin.length === 1 && unpin[0].attrs["aria-label"].indexOf(LABELS.unpin_page) === 0 && unpin[0].textContent === "", unpin[0] && unpin[0].attrs);
ok("Now is drawn only while the frame says a call is live", text(nav).indexOf(LABELS.now_section) < 0 &&
   text(drawSidebar(fakeDoc(), model, { live: { title: "Weekly", href: "?m=1" } })).indexOf(LABELS.now_section) >= 0);
ok("no missing mark anywhere in the sidebar", text(nav).indexOf(MISSING) < 0);

// the “me” row: the person's name, else their email; neither: no name at all, never “—”
ok("me: the name first", meName({ name: " Ruth ", email: "a@x-io.test" }) === "Ruth");
ok("me: else the email", meName({ name: "", email: "member_10@example.com" }) === "member_10@example.com");
ok("me: neither known, no name", meName({}) === null && meName(null) === null && meName({ name: "   " }) === null);
ok("me: the foot never draws the missing mark for the name", /if \(name\) foot\.appendChild\(el\("span", "shell-viewer", name\)\)/.test(src) && /name \? Array\.from\(name\)\[0\]\.toUpperCase\(\) : ""/.test(src));

// the host's viewer read (host.js ask("viewer")): whoami's record, a JSON body's name then email, a plain-text body as the name
const host = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8"), vAt = host.indexOf('if (call === "viewer") return brain.whoami().then(function (who) {');
const vSrc = host.slice(host.indexOf("{", host.indexOf("function (who)", vAt)) + 1, host.indexOf("\n        });", vAt));
const viewerOf = new Function("who", vSrc);
ok("host viewer: a JSON body's name", viewerOf({ node: { id: "1", body: '{"name":"Ruth","email":"a@x-io.test"}' } }).name === "Ruth");
ok("host viewer: no name, the email", meName(viewerOf({ node: { id: "1", body: '{"kind":"Person","email":"m10@x-io.test"}' } })) === "m10@x-io.test");
ok("host viewer: a plain-text body is the name", meName(viewerOf({ node: { body: "member 10" } })) === "member 10");
ok("host viewer: neither known, no viewer (no “—”)", viewerOf({ node: { body: '{"kind":"Person"}' } }) === null && viewerOf({ node: { body: "  " } }) === null && viewerOf(null) === null);

const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
ok(".ni: 8px 10px, 8px radius, 14px", /\.ni \{[^}]*padding: 8px 10px; border-radius: 8px; font-size: 14px/.test(css));
ok("current .ni: the --fill background", /\.ni\[aria-current="page"\] \{ background: var\(--fill\)/.test(css));
ok("tablet: a 76px rail between 701 and 1180", /@media \(min-width: 701px\) and \(max-width: 1180px\) \{\s*\.shell-app \{ --shell-nav: 76px; \}/.test(css));
// a rule sits inside a phone block when the braces opened since the nearest “@media (max-width: 700px) {” before it are that block's alone
const inPhone = (rule) => { const i = css.indexOf(rule), m = css.lastIndexOf("@media (max-width: 700px) {", i); let d = 0;
  if (i < 0 || m < 0) return false; for (const c of css.slice(m, i)) d += c === "{" ? 1 : c === "}" ? -1 : 0; return d === 1 };
ok("phone: 52px top bar, 64px tab bar items at 700 and under", inPhone(".shell-app { --shell-top: 52px; }") && inPhone(".shell-app-tabbed { --shell-bar-item: 64px;")
  && /\.shell-bar-item \{[^}]*min-height: var\(--shell-bar-item\)/.test(css));
const own = require("./source.js").css(/\.ni\b|shell-(prims?|unpin|pinned|spacer|settings-row|entry|entries|fold|now|side-foot|viewer|bar-item)\b/);
ok("no colour literal in the sidebar's rules", own.length > 500 && !/#[0-9a-fA-F]{3,8}\b/.test(own), (own.match(/[^\n]*#[0-9a-fA-F]{3,8}\b[^\n]*/) || [])[0]);
console.log(fails ? fails + " failed" : "sidebar mock all passed"); process.exitCode = fails ? 1 : 0;
