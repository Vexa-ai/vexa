// node brain/packages/shell/tests/sidebargaps_test.js · what the sidebar does at each width and when a part is empty:
// (1) a phone's top bar: the last crumb as a centred title, the crumbs hidden, a search press on the right that opens the sidebar
// on its search; (2) on a desktop the search box is out of sight until the brand row's search press; (3) Hidden and Edit sidebar
// end Settings' fold, the old More box only with no Settings; (4) a primitive with nothing under it is not drawn, muted while the lists are read,
// in the sidebar and in the tab bar. The drawing is checked here; phone_test.js checks (1), (2) and (4) live in Chromium
const fs = require("fs"), path = require("path");
const { LABELS } = require("./compiled.js");
const { drawSidebar, leadOf, hereHref } = require("../ui/sidebar.js");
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
const src = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8"), css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
const E = function (label, pkg, kind, under) { return Object.assign({ label: label, pin: "shown", package: pkg, kind: kind }, under ? { under: under } : {}) };
const model = { pins: "p", hidden: ["P2:Thing"], unpinned: [E("Gone", "P2", "Thing", "crm")], entries: [
  E("A", "P1", "Rec", "meetings"), E("B", "P1", "Other", "crm"), E("Odd", "P3", "Stray"),
  { label: "Settings", pin: "fixed", package: "Shell", list: "settings", last: true } ] };
const href = function (e) { return "?l=" + e.package + ":" + (e.list || e.kind) };

// (4) the empty primitive
const nav = drawSidebar(fakeDoc(), model, { href: href, editable: true });
const labs = all(nav, function (x) { return /^shell-prim-label/.test(x.className) });
const empty = labs.filter(function (x) { return /shell-prim-empty/.test(x.className) });
ok("(4) a primitive with nothing under it is not drawn", empty.length === 0 && labs.length === 4, labs.length);
const reading = all(drawSidebar(fakeDoc(), { pins: "p", hidden: [], unpinned: [], entries: [] }, { href: href }), function (x) { return /shell-prim-empty/.test(x.className) });
ok("(4) while no list is read yet they are muted and aria-disabled, unlinked", reading.length === 4 && reading.every(function (x) { return x.tag === "span" && x.attrs["aria-disabled"] === "true" && !x.attrs.href }), labs.map(function (x) { return [x.className, x.attrs] }));
ok("(4) a primitive with entries is a plain link", labs.filter(function (x) { return x.attrs.href }).every(function (x) { return x.className === "shell-prim-label" && !x.attrs["aria-disabled"] }));
ok("(4) the tab bar copies the mark onto its item", /a\.classList\.add\("shell-prim-empty"\); a\.setAttribute\("aria-disabled", "true"\)/.test(src));
ok("(4) shell.css: muted, no hover", /\.shell-prim-empty \{ opacity: \.45; cursor: default; \}/.test(css) && /\.ni:has\(> \.shell-prim-empty\):hover \{ background: none; \}/.test(css) && /\.shell-bar-item\.shell-prim-empty/.test(css));

// (3) More: Hidden and Edit sidebar at the foot of Settings' fold
ok("(3) Settings not open: no More box, no Hidden, no Edit sidebar", all(nav, function (x) { return /shell-more-menu|shell-hidden-menu|shell-edit-open/.test(x.className) }).length === 0);
const onSet = onPage(drawSidebar(fakeDoc(), model, { href: href, editable: true, active: "Shell:settings" }));
const fold = all(onSet, function (x) { return /(^| )shell-fold( |$)/.test(x.className) })[0];
ok("(3) on Settings: its fold is the folded pages, then Hidden (n), then Edit sidebar", !!fold && fold.kids.map(function (k) { return k.className }).join("|") ===
   "shell-fold-item|shell-fold-item shell-hidden-menu|shell-fold-item shell-edit-open" && text(fold).indexOf("Odd") >= 0 && text(fold).indexOf(LABELS.hidden_entries) >= 0, fold && fold.kids.map(function (k) { return k.className }));
ok("(3) on Settings: no More box", all(onSet, function (x) { return /shell-more-menu/.test(x.className) }).length === 0);
const bare = Object.assign({}, model, { entries: model.entries.slice(0, 2).concat([{ label: "Settings", pin: "fixed", package: "Shell", list: "settings" }]) });
const bareFold = all(onPage(drawSidebar(fakeDoc(), bare, { href: href, editable: true, active: "Shell:settings" })), function (x) { return /(^| )shell-fold( |$)/.test(x.className) });
ok("(3) Settings with nothing folded under it: a fold is made for Hidden and Edit sidebar", bareFold.length === 1 && bareFold[0].kids.length === 2);
const noSet = Object.assign({}, model, { entries: model.entries.slice(0, 3) });
const ns = drawSidebar(fakeDoc(), noSet, { href: href, editable: true });
ok("(3) no Settings entry: the old More box holds Hidden and Edit sidebar", all(ns, function (x) { return x.className === "shell-more-menu" }).length === 1 &&
   all(ns, function (x) { return x.className === "shell-hidden-menu" }).length === 1 && all(ns, function (x) { return x.className === "shell-edit-open" }).length === 1);

// the tablet's rail has the top bar's press and a box floating beside it
ok("a tablet (701 to 1180 px) shows the search press and, once pressed, the box", /@media \(min-width: 701px\) and \(max-width: 1180px\) \{[^@]*\.shell-app \.shell-top-find \{ display: inline-grid; \}[^@]*\.shell-app-find \.shell-sidebar \.shell-search \{ display: block !important; position: fixed;/.test(css));

ok("a sidebar row is pressed on its whole height, 44 px on a phone", /\.shell-prim > a\.shell-prim-label \{ margin: -8px -10px; padding: 8px 10px; \}/.test(css) && /\.shell-prim > \.shell-prim-label \{ min-height: 44px;/.test(css));
ok("a folded section's title draws a chevron", /\.shell-title\[role="button"\]::after/.test(css) && /\[aria-expanded="true"\]::after/.test(css));

// (2) desktop search: hidden by default, a press in the brand row shows it
ok("(2) shell.css: the search box hidden until shell-app-find (or with no brand row)", /\.shell-app \.shell-search \{ display: none; \}/.test(css) && /\.shell-app\.shell-app-find \.shell-search, \.shell-app \.shell-search\.shell-search-bare \{ display: block; \}/.test(css));
ok("(2) the brand row carries a search press, named Search, that shows and focuses the box", /brandEl\.appendChild\(el\("button", "shell-icon-btn shell-brand-find"\)\)/.test(src) && /fb\.setAttribute\("aria-label", LABELS\.search\)/.test(src) && /function openFind\(\)/.test(src));

// (1) the phone's top bar
ok("(1) the top bar has a title span set to the last crumb", /el\("span", "shell-top-title"\)/.test(src) && /titleEl\.textContent = lastC/.test(src));
ok("(1) a search press on the right opens the sidebar on its search", /findB\.addEventListener\("click", function \(\) \{ if \(rail\(\)\) \{[^\n]*openFind\(\); return \} setOpen\(true\); openFind\(\) \}\)/.test(src) && /top\.appendChild\(findB\)/.test(src));
ok("(1) shell.css: phone hides the crumbs, the title leads the bar, the presses keep icons only; a desktop shows neither", /\.shell-top-title, \.shell-app \.shell-top-find \{ display: none; \}/.test(css) &&
   /@media \(max-width: 700px\) \{\s*\.shell-app \.shell-crumbs \{ display: none; \}\s*\.shell-app \.shell-top-title \{ display: block; order: -1; flex: 1 1 auto; min-width: 0;/.test(css) && /\.shell-app \.shell-app-top button:has\(> svg\) > :is\(\.shell-ref-word, \.shell-bar-word, \.shell-pin-now\) \{ display: none; \}/.test(css));
const gaps = require("./source.js").css(/shell-(top-title|top-find|crumbs|search|brand-find|prim-empty|prim|pin-now)(?![\w-])/);
ok("no colour literal in the rules of the search, the top bar and the primitives", gaps.length > 3000 && !/#[0-9a-fA-F]{3,8}\b/.test(gaps));

// (a) a fixed entry with under never leads its primitive ahead of the owner; lowest layer, then rank
const W = { label: "Waiting", pin: "fixed", package: "Shell", list: "waiting", under: "spaces", layer: 1 };
const S2 = { label: "Spaces", pin: "shown", package: "P5", kind: "Space", under: "spaces", layer: 5, rank: 50 };
const D2 = { label: "Docs", pin: "shown", package: "P4", kind: "Doc", under: "spaces", layer: 4, rank: 60 };
const R2 = { label: "Ranked", pin: "shown", package: "P4", kind: "Ranked", under: "spaces", layer: 4, rank: 10 };
ok("a fixed entry never leads: the owner's entry does", leadOf([W, S2]) === S2);
ok("lowest layer first, then rank", leadOf([W, S2, D2]) === D2 && leadOf([W, S2, D2, R2]) === R2);
ok("a fixed entry alone still leads", leadOf([W]) === W);
const wm = { entries: [W, S2, { label: "Settings", pin: "fixed", package: "Shell", list: "settings" }] };
const sp = all(drawSidebar(fakeDoc(), wm, { href: href }), function (x) { return x.attrs && x.attrs["data-prim"] === "spaces" })[0];
ok("drawn: Spaces links to the Spaces page, not Waiting", sp.kids[0].attrs.href === "?l=P5:Space", sp.kids[0].attrs);
// (b) a live call's href: a same-origin path or query only
ok("live href: a path or a query is kept", hereHref("/?m=1") === "/?m=1" && hereHref("?m=1") === "?m=1");
ok("live href: another origin, a script, a protocol-relative or a backslash path is dropped", ["https://evil.test/", "javascript:alert(1)", "//evil.test", "/\\evil.test", "/a b", null, 3].every(function (h) { return hereHref(h) === null }));
const bad = drawSidebar(fakeDoc(), model, { live: { title: "Weekly", href: "javascript:alert(1)" } });
const nowIt = all(bad, function (x) { return /shell-now-item/.test(x.className) })[0];
ok("live href: a bad one is drawn as text, no href", !!nowIt && nowIt.tag === "span" && !nowIt.attrs.href);
console.log(fails ? fails + " failed" : "sidebar gaps all passed"); process.exitCode = fails ? 1 : 0;
