/* node brain/packages/shell/tests/phone_test.js · every page fits a 375 px phone: drawn by compose.js with shell.css in a
 * headless Chromium, its scrollWidth is never wider than its clientWidth. The pages are the compiled Contact, Org and Story pages,
 * plus one page holding every component that has rows (a dated thread among them, its long rows opened by their More button),
 * over made-up values with long unbroken tokens.
 * Needs Playwright's headless_shell (PLAYWRIGHT_BROWSERS_PATH or ~/Library/Caches/ms-playwright); without it, says so and fails. */
const fs = require("fs"), os = require("os"), path = require("path");
const { execFileSync } = require("child_process");

const UI = path.resolve(__dirname, "../ui"), OPEN = path.resolve(__dirname, "../../../installer");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

function shell() {
  const roots = [process.env.PLAYWRIGHT_BROWSERS_PATH, path.join(os.homedir(), "Library/Caches/ms-playwright"), path.join(os.homedir(), ".cache/ms-playwright")].filter(Boolean);
  for (const r of roots) {
    if (!fs.existsSync(r)) continue;
    for (const d of fs.readdirSync(r).filter(function (x) { return x.indexOf("chromium_headless_shell") === 0 }).sort().reverse())
      for (const sub of fs.readdirSync(path.join(r, d))) {
        const bin = path.join(r, d, sub, "headless_shell");
        if (fs.existsSync(bin)) return bin;
      }
  }
  return null;
}

const compiled = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)",
  "t = lambda p, n: json.loads(compile_package(S, p)['types/%s.json' % n])['composition']",
  "print(json.dumps({'person': t('people', 'Person'), 'org': t('people', 'Company'), 'story': t('sample', 'Story'),",
  "  'contract': json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])}))"].join("\n")], { cwd: OPEN }));

const LONG = "an_unbroken_token_" .repeat(12), URL = "https://example.test/" + "path/".repeat(20) + "?q=" + "x".repeat(60);
const rows = { page: { c: "frame", p: { eyebrow: LONG, title: { read: "it", of: "/name" } }, kids: [
  { c: "kv", p: { rows: [{ label: LONG, value: { read: "it", of: "/fields/url" } }] } },
  { c: "section", p: { title: LONG }, kids: [
    { c: "refs", p: { items: { read: "it", of: "/fields/refs" } } },
    { c: "thread", p: { items: { read: "it", of: "/fields/lines" } } },
    { c: "thread", p: { items: { read: "it", of: "/fields/lines" }, by: "day" } }] },
  { c: "table", p: { columns: [{ key: "name", label: "Name", as: "text" }, { key: "url", label: LONG, as: "text" }, { key: "n", label: "Count", as: "number" },
    { key: "state", label: "State", as: "chip" }, { key: "at", label: "Updated", as: "when" }], rows: { read: "it", of: "/fields/trows" }, filters: "state" } },   // a long value among the filter's picks
  { c: "text", p: { value: { read: "it", of: "/fields/md" } } }] },
  v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } } };
const record = { name: "A name " + LONG, fields: { title: LONG, email: LONG + "@example.test", domain: URL, about: URL,
  number: "P1", state: LONG, url: URL, refs: [{ key: "k", name: LONG }],
  lines: [{ who: "2026-11-27T18:13:54Z", text: (URL + " " + LONG + " ").repeat(4), source: URL + "; mail:" + LONG + "; mail:x" },
    { who: "2026-11-27", text: LONG }, { text: LONG }],
  gnodes: [{ key: "k", name: LONG, kind: "Person" }, { key: "a", name: LONG, kind: "Company" }, { key: "b", name: "B", kind: "Card" }],
  gedges: [{ from: "k", to: "a", kind: "in" }, { from: "b", to: "a", kind: "about" }],
  trows: [{ key: "r1", name: LONG, url: URL, n: 12345678, state: LONG, at: "2026-11-27T18:13:54Z" }, { key: "r2", state: "Open" }],
  md: "# " + LONG + "\n\n" + URL + " `" + LONG + "`\n\n| a | " + LONG + " | c |\n|---|---|---|\n| " + URL + " | " + LONG + " | 3 |\n\n```\n" + LONG + LONG + "\n```" } };
const pages = { person: compiled.person, org: compiled.org, story: compiled.story, rows: rows };

const CW = require("./compiled.js");
const bin = shell();
if (!bin) { ok("headless Chromium is here", false, "no Playwright headless_shell found: not run"); process.exit(1) }

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "shell-phone-"));
const read = function (f) { return fs.readFileSync(path.join(UI, f), "utf8") };
Object.keys(pages).forEach(function (name) {
  const html = "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
    "<style>body{margin:0}" + CW.COLORS_CSS + read("shell.css") + "</style></head><body><div id=out></div>" +
    "<script>" + read("words.js") + "</script>" + "<script>setWords(" + JSON.stringify(CW.WORDS) + "," + JSON.stringify(CW.ICONS) + ")</script>" +
    ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "head.js", "compose.js"].map(function (f) { return "<script>" + read(f) + "</script>" }).join("") +
    "<script>var P=" + JSON.stringify(pages[name]) + ",C=" + JSON.stringify(compiled.contract) + ",R=" + JSON.stringify(record) + ";" +
    "shellCompose.draw(document,P,C,{ask:function(c){return Promise.resolve(c==='read'?R:[R.fields])},href:function(k){return '?'+k}},'k')" +
    ".then(function(r){document.getElementById('out').appendChild(r.el);shellCompose.fit(r.el);" +
    "var bs=r.el.querySelectorAll('.shell-more');bs.forEach(function(b){if(!b.hidden)b.click()});" +
    "(function(){var d=document.documentElement;window.__w=[].filter.call(r.el.querySelectorAll(\"*\"),function(e){return e.getBoundingClientRect().right>376}).slice(0,6).map(function(e){return e.tagName+\".\"+(e.getAttribute(\"class\")||\"\")});" +
    "var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify([d.scrollWidth,d.clientWidth,r.refusals,r.el.querySelectorAll('.shell-more[aria-expanded=true]').length,[].map.call(r.el.querySelectorAll('.shell-chip'),function(c){return c.textContent}),window.__w,[].map.call(r.el.querySelectorAll('.shell-graph-svg text'),function(t){var s=t.ownerSVGElement,vb=s.viewBox.baseVal;return t.getClientRects().length?parseFloat(getComputedStyle(t).fontSize)*s.clientWidth/vb.width:99}),[].reduce.call(r.el.querySelectorAll('.shell-grid tbody tr'),function(o,tr){[].forEach.call(tr.children,function(td){if(td.getClientRects().length&&td.scrollHeight>td.clientHeight+1)o.push('spills:'+td.getAttribute('data-key'))});var b=[].map.call(tr.children,function(td){return td.getBoundingClientRect()}).filter(function(x){return x.width&&x.height});b.forEach(function(x,i){b.slice(i+1).forEach(function(y){if(Math.min(x.right,y.right)-Math.max(x.left,y.left)>1&&Math.min(x.bottom,y.bottom)-Math.max(x.top,y.top)>1)o.push(Math.round(x.top)+'/'+Math.round(y.top))})});return o},[]),[].filter.call(r.el.querySelectorAll('.shell-kv .shell-row'),function(w){var a=w.querySelector('dt'),b=w.querySelector('dd');return a&&b&&Math.abs(a.getBoundingClientRect().top-b.getBoundingClientRect().top)>4}).length,[].filter.call(r.el.querySelectorAll('.shell-grid td:not(.shell-grid-ref)'),function(td){return td.getClientRects().length&&td.querySelector('.shell-missing')}).length,[].map.call(r.el.querySelectorAll('select'),function(e){return Math.round(e.getBoundingClientRect().right)})]);document.title=s.textContent;document.body.appendChild(s)})()})" +
    "</script></body></html>";
  const file = path.join(dir, name + ".html");
  fs.writeFileSync(file, html);
  const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=375,812",
    "--virtual-time-budget=10000", "--dump-dom", "file://" + file], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 64 * 1024 * 1024 });
  const m = /<pre id="fit">([^<]*)<\/pre>/.exec(dom);
  const fit = m ? JSON.parse(m[1].replace(/&quot;/g, '"')) : null;
  ok("phone 375: " + name + " is drawn, with no refusals", !!fit && fit[2].length === 0, fit);
  ok("phone 375: " + name + " has no horizontal scroll", !!fit && fit[0] <= fit[1], fit);
  // on a phone a field's label and value share a line
  ok("phone 375: " + name + "'s fields sit label beside value", !!fit && fit[8] === 0, fit && fit[8]);
  if (name === "rows") {
    ok("phone 375: rows was measured with a long row opened", !!fit && fit[3] > 0, fit);
    // a value that is missing takes no room in the row
    // a pick is never wider than the screen, however long its longest value
    ok("phone 375: a filter pick of a long value stays inside the screen", !!fit && fit[10].length > 0 && fit[10].every(function (x) { return x <= 375 }), fit && fit[10]);
    ok("phone 375: a table row shows no missing values", !!fit && fit[9] === 0, fit && fit[9]);
    // a row's values never overlap one another
    ok("phone 375: a table row's values never overlap", !!fit && Array.isArray(fit[7]) && fit[7].length === 0, fit && fit[7]);
    ok("phone 375: in the browser, a chip counts with the compiled words' mark", !!fit && fit[4].indexOf("mail \u00d72") >= 0 && !/undefined/.test(fit[4].join(" ")), fit && fit[4]);
  }
});
// ── cards and bars at 375 px, in the markup the Shell draws (sidebar.js Set up cards, compose.js strip, waits, tab row, Start press):
// a long command scrolls in its card, nothing sits on a card's edge, the tab row scrolls under a fade, the press clears the tab bar
const CMD = "curl -X POST https://api.cloud.vexa.ai/bots -H \"X-API-Key: YOUR_API_KEY\" -H \"Content-Type: application/json\" -d '{\"platform\": \"google_meet\", \"native_meeting_id\": \"abc-defg-hij\"}'";
const CTX = ["", "shell-dev"], PRE = CTX.length + 1;   // the Set up and Developer cards, then Self-host's
const chromeBody = "<div class='shell-app shell-app-tabbed'><nav class='shell-tabbar'>" + ["a", "b", "c", "d"].map(function (t) { return "<a class='shell-bar-item'>" + t + "</a>" }).join("") + "</nav>" +
  "<div class='shell-app-content'>" +
  CTX.map(function (c) { return "<div class='shell-settings " + c + "'><section class='shell-set-card shell-start-card'><div class='shell-start-head'><h2 class='shell-set-title'>Send a bot</h2></div>" +
    "<p class='shell-setting-sub'>One call.</p><pre class='shell-setting-code'>" + CMD.replace(/</g, "&lt;") + "</pre><button class='shell-setting-act'>Copy</button></section></div>" }).join("") +
  "<div class='shell-settings shell-selfhost'><div class='shell-use-grid'><section class='shell-set-card shell-use-card'><h2 class='shell-set-title'>Docker Compose</h2><p class='shell-setting-sub'>A pilot.</p>" +
    "<pre class='shell-setting-code'>" + CMD.replace(/</g, "&lt;") + "</pre><div class='shell-edit-row'><button class='shell-setting-act'>Copy</button><a class='shell-setting-act'>Open docs</a></div></section></div></div>" +
  "<div class='shell-frame'><div class='shell-main'><div class='shell-strip shell-n0'><a class='shell-strip-item'><span class='shell-strip-count'>0</span><span>working</span></a><a class='shell-strip-item'><span class='shell-strip-count'>0</span><span>stuck</span></a></div>" +
  "<div class='shell-table-box'><nav class='shell-tabs'>" + ["Waiting", "Claimed", "Done", "Failed", "Closed", "All"].map(function (t) { return "<a class='shell-tab'>" + t + "</a>" }).join("") +
  "<span class='shell-tabs-gap'></span><button class='shell-ref-btn shell-pri shell-sm shell-newview'>New view</button></nav></div>" +
  "<div class='shell-waits'><p class='shell-empty'>Nothing waits on you</p></div></div>" +
  // boxes.js: a Cards view card holds an SVG sparkline (class shell-spark); a triage row holds bars of its own (shell-triage-trend)
  "<div class='shell-card'><div class='shell-card-num'><span class='shell-card-v'>3</span><svg class='shell-spark' viewBox='0 0 110 36'><polyline points='0,30 110,6'/><circle cx='110' cy='6' r='3.5'/></svg></div></div>" +
  "<label class='shell-triage-row'><input type='checkbox'><div class='shell-who'>A name</div><span class='shell-triage-trend' id='bars'><i></i><i class='shell-triage-trend-z'></i></span>" +
    "<span class='shell-triage-status'>Open</span><span class='shell-num'>1</span><span class='shell-triage-when'>now</span></label>" +
  "<p id='last'>The last row</p></div>" +
  "<div class='shell-head shell-head-start'><button class='shell-start-press'>Start a meeting</button></div></div></div>";
const chromeScript = "(" + function () {
  var q = function (s, r) { return (r || document).querySelector(s) }, px = function (e, p) { return parseFloat(getComputedStyle(e)[p]) };
  var tabs = q(".shell-tabs"), nv = q(".shell-newview"), before = getComputedStyle(nv, "::before"), strip = q(".shell-main > .shell-strip"), empty = q(".shell-waits > .shell-empty");
  var out = { page: [document.documentElement.scrollWidth, document.documentElement.clientWidth],
    pre: [].map.call(document.querySelectorAll("pre.shell-setting-code"), function (e) { var c = e.closest(".shell-set-card").getBoundingClientRect();
      return [getComputedStyle(e).whiteSpace, e.scrollWidth > e.clientWidth, e.getBoundingClientRect().right <= c.right] }),
    gap: [].map.call(document.querySelectorAll(".shell-set-card"), function (c) { return [px(c, "paddingTop"), Math.round(c.getBoundingClientRect().bottom - c.lastElementChild.getBoundingClientRect().bottom)] }),
    strip: [px(strip, "paddingTop"), px(strip, "paddingBottom"), Math.round(strip.getBoundingClientRect().bottom - strip.lastElementChild.getBoundingClientRect().bottom)],
    spark: [q("svg.shell-spark").getBoundingClientRect().width, q("svg.shell-spark").getBoundingClientRect().height, getComputedStyle(q("svg.shell-spark")).display],
    bars: [q("#bars").getBoundingClientRect().width, q("#bars").getBoundingClientRect().height, getComputedStyle(q("#bars")).display, getComputedStyle(q(".shell-triage-row")).gridTemplateColumns.split(" ")[2]],
    empty: [px(empty, "paddingLeft"), px(empty, "paddingTop")],
    tabs: [getComputedStyle(tabs).overflowX, tabs.scrollWidth > tabs.clientWidth, getComputedStyle(nv).position, before.content, before.backgroundImage.indexOf("linear-gradient") === 0],
    fab: [Math.round(q(".shell-start-press").getBoundingClientRect().bottom), Math.round(q(".shell-tabbar").getBoundingClientRect().top), Math.round(q(".shell-start-press").getBoundingClientRect().top)] };
  window.scrollTo(0, 1e5); out.end = Math.round(q("#last").getBoundingClientRect().bottom);
  var s = document.createElement("pre"); s.id = "fit"; s.textContent = JSON.stringify(out); document.body.appendChild(s);
}.toString() + ")()";
fs.writeFileSync(path.join(dir, "chrome.html"), "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'><style>body{margin:0}" +
  CW.COLORS_CSS + read("shell.css") + "</style></head><body>" + chromeBody + "<script>" + chromeScript + "</script></body></html>");
const chromeAt = function (w) {
  const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + w + ",812", "--dump-dom", "file://" + path.join(dir, "chrome.html")], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
  const m = /<pre id="fit">([^<]*)<\/pre>/.exec(dom); return m ? JSON.parse(m[1].replace(/&quot;/g, '"')) : {};
}, K = chromeAt(375), W = chromeAt(1000);   // the triage row is a grid only on a wide window; on a phone it hides its bars
ok("phone 375: a long command never widens the page (Set up, Developer, Self-host)", !!K.page && K.page[0] <= K.page[1], K.page);
ok("phone 375: a long command scrolls inside its card, kept on one line, in Set up, Developer and Self-host alike",
  !!K.pre && K.pre.length === PRE && K.pre.every(function (x) { return x[0] === "pre" && x[1] && x[2] }), K.pre);
ok("phone 375: a card ending in a button has as much below it as above", !!K.gap && K.gap.length === PRE && K.gap.every(function (x) { return Math.abs(x[0] - x[1]) <= 1 }), K.gap);
ok("phone 375: the stats strip's card is padded evenly, its text clear of the bottom edge",
  !!K.strip && K.strip[0] === K.strip[1] && K.strip[2] >= K.strip[1], K.strip);
ok("a Cards sparkline (svg) keeps its 110 x 36 box and a triage row's bars keep their column and their 24 px, neither taking the other's rules",
  !!W.spark && W.spark[0] === 110 && W.spark[1] === 36 && W.spark[2] !== "flex" && !!W.bars && W.bars[0] === parseFloat(W.bars[3]) && W.bars[1] === 24 && W.bars[2] === "flex", [W.spark, W.bars]);
ok("phone 375: an empty list in a bar is padded, not flush to its edge", !!K.empty && K.empty[0] >= 12 && K.empty[1] >= 8, K.empty);
ok("phone 375: a card's tab row scrolls, with a fade into the card at its right edge", !!K.tabs && K.tabs[0] === "auto" && K.tabs[1] && K.tabs[2] === "sticky" && K.tabs[3] === '""' && K.tabs[4], K.tabs);
ok("phone 375: the Start press floats clear above the tab bar", !!K.fab && K.fab[0] <= K.fab[1], K.fab);
ok("phone 375: a page scrolls its last row clear of the tab bar and of the press above it", !!K.fab && K.end <= K.fab[2] && K.end <= K.fab[1], [K.end, K.fab]);

// ── the app frame (sidebar.js mount) at 375 px: the sidebar closed takes no width, opens over the page and closes by Esc; the
// top bar fits; every chrome word is from the compiled words or the data
const LBL = CW.LABELS;
const MODEL = { pins: "p", group: { id: "g1", name: "Operator" }, groups: [{ id: "g1", name: "Operator" }], unpinned: [], hidden: [], entries: [
  { label: "Waiting", pin: "fixed", list: "waiting", count: 3, icon: "waiting", under: "spaces" },
  { label: "People", pin: "shown", kind: "Person", package: "People", section: "People", icon: "person", under: "crm" }, { label: "Companies", pin: "shown", kind: "Company", package: "People", section: "People", under: "crm" },
  { label: "Docs", pin: "shown", kind: "Doc", package: "Documents", section: "Documents", icon: "doc", under: "wiki" },
  { label: "Tasks", pin: "shown", kind: "Task", package: "Cards", section: "Cards", icon: "task" }, { label: "Questions", pin: "shown", kind: "Question", package: "Cards", section: "Cards", icon: "task" }] };
const VIEWER = { name: "Viewer " + LONG };
const DATA = MODEL.entries.map(function (e) { return e.label }).concat(["People", "Documents", "Cards", "Operator", "3", VIEWER.name, "V", record.name]);
const appHtml = "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
  "<style>" + CW.COLORS_CSS + read("shell.css") + "</style></head><body><div id=app></div>" +
  "<script>" + read("words.js") + "</script>" +
  ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "head.js", "compose.js", "sidebar.js"].map(function (f) { return "<script>" + read(f) + "</script>" }).join("") +
  "<script>var P=" + JSON.stringify(rows) + ",C=" + JSON.stringify(compiled.contract) + ",R=" + JSON.stringify(record) + ",M=" + JSON.stringify(MODEL) + ",V=" + JSON.stringify(VIEWER) + ",WD=" + JSON.stringify(CW.WORDS) + ",IC=" + JSON.stringify(CW.ICONS) + ",D=" + JSON.stringify(DATA) + ",L=" + JSON.stringify(Object.values(LBL)) + ";" +
  "var B={ask:function(c){return Promise.resolve(c==='read'?R:[R.fields])},href:function(k){return '?'+k},search:function(){return Promise.resolve([])}};" +
  "var out={},W=375,f=shellFrame.mount(document,document.getElementById('app'),{brain:B,contract:C,model:M,viewer:V,active:'People:Person',words:WD,icons:IC,href:function(e){return '#'+e.label}});" +
  "function over(){var d=document.documentElement;return d.scrollWidth>d.clientWidth}" +
  "function key(){document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))}" +
  "f.show(P,'k',{label:'People',href:'#People'}).then(function(){setTimeout(function(){" +
  "var side=document.querySelector('.shell-sidebar'),menu=document.querySelector('.shell-menu'),top=document.querySelector('.shell-app-top'),c=document.querySelector('.shell-app-content');" +
  "var bgOf=function(e){return getComputedStyle(e).backgroundColor},app=document.querySelector('.shell-app');" +
  "out.doc=[getComputedStyle(document.body).marginTop,getComputedStyle(document.body).marginLeft,bgOf(document.documentElement)===bgOf(app),bgOf(document.body)===bgOf(app)];" +
  "document.documentElement.classList.add('shell-dark');out.docDark=[bgOf(document.documentElement)===bgOf(app),bgOf(document.documentElement)];document.documentElement.classList.remove('shell-dark');" +
  "out.closed=[side.getBoundingClientRect().right<=0,getComputedStyle(side).visibility==='hidden',c.getBoundingClientRect().left===0,!over()];" +
  "var tb=document.querySelector('.shell-tabbar'),ti=tb?[].slice.call(tb.querySelectorAll('.shell-bar-item')):[];out.tabs=[ti.length,ti.map(function(t){return t.textContent}).join('|'),tb&&Math.round(tb.getBoundingClientRect().bottom),ti.every(function(t){return t.getBoundingClientRect().height>=44}),tb&&tb.querySelectorAll('.shell-bar-on').length];" +
  "out.cur=[].map.call(document.querySelectorAll('.shell-prim[aria-current=page] > .shell-prim-label'),function(e){return e.textContent});out.fold=document.querySelectorAll('.shell-collapse').length;out.sw=document.querySelectorAll('.shell-group, .shell-group-select').length;" +
  "var rgb=function(c){return (c.match(/[\\d.]+/g)||[]).slice(0,3).map(Number)},lum=function(c){var v=rgb(c).map(function(x){x/=255;return x<=.03928?x/12.92:Math.pow((x+.055)/1.055,2.4)});return .2126*v[0]+.7152*v[1]+.0722*v[2]},ratio=function(a,b){var x=lum(a),y=lum(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)};" +
  "var icon=function(){var i=document.querySelector('.shell-prim:not([aria-current]) > a.shell-prim-label .shell-icon');return i?[i.getBoundingClientRect().width,!i.querySelector('[fill]:not([fill=none])'),ratio(getComputedStyle(i).color,bgOf(side))]:null};" +
  "out.icons=[document.querySelectorAll('.shell-sidebar .shell-prim-label .shell-icon').length,icon()];document.documentElement.classList.add('shell-dark');out.iconsDark=icon();document.documentElement.classList.remove('shell-dark');out.top=[].filter.call(top.querySelectorAll(':scope > *, .shell-crumbs > li'),function(e){var r=e.getBoundingClientRect();return !(r.right<=W+0.5&&r.left>=-0.5)}).map(function(e){return e.className+':'+Math.round(e.getBoundingClientRect().right)}).concat(top.scrollWidth<=top.clientWidth?[]:['scroll']);" +
  "menu.click();setTimeout(function(){out.open=[Math.abs(side.getBoundingClientRect().left)<0.5&&side.getBoundingClientRect().right>0||side.getBoundingClientRect().left,getComputedStyle(side).visibility==='visible',menu.getAttribute('aria-expanded')==='true',side.contains(document.activeElement),!over()];" +
  "var ws=[];[].forEach.call(document.querySelectorAll('.shell-sidebar *, .shell-app-top *'),function(e){[].forEach.call(e.childNodes,function(t){if(t.nodeType===3&&t.textContent.trim())ws.push(t.textContent.trim())});['placeholder','aria-label'].forEach(function(a){if(e.getAttribute(a))ws.push(e.getAttribute(a))})});" +
  "out.words=ws.filter(function(w){return L.indexOf(w)<0&&D.indexOf(w)<0});" +
  "key();setTimeout(function(){out.shut=[getComputedStyle(side).visibility==='hidden',document.activeElement===menu,!over()];" +
  "setTimeout(function(){" +
  "f.show(P,'k',{label:'Companies',href:'#Companies',active:'People:Company'}).then(function(){return f.show(P,'k',{label:'Docs',href:'#Docs',active:'Documents:Doc'})}).then(function(){out.curTwice=[].map.call(document.querySelectorAll('.shell-prim[aria-current=page] > .shell-prim-label'),function(e){return e.textContent});" +
  "var c2=document.querySelector('.shell-app-content');f.wait();out.pend=[c2.classList.contains('shell-pending'),c2.querySelectorAll(':scope > .shell-skeleton').length,c2.children.length];" +
  "setTimeout(function(){out.pendLate=[c2.querySelectorAll(':scope > .shell-skeleton').length,c2.classList.contains('shell-pending')];f.show(P,'k',{label:'People',href:'#People'}).then(function(){out.pendDone=[c2.classList.contains('shell-pending'),c2.querySelectorAll(':scope > .shell-skeleton').length,c2.getAttribute('aria-busy')];" +
  "var tt=document.querySelector('.shell-top-title'),fd=document.querySelector('.shell-top-find'),cr=document.querySelector('.shell-crumbs'),tr=tt.getBoundingClientRect(),fr=fd.getBoundingClientRect();" +
  "out.title=[tt.textContent,getComputedStyle(tt).display!=='none',getComputedStyle(tt).textAlign==='left'&&tr.left>=0&&tr.right<=fr.left+0.5,getComputedStyle(cr).display==='none',getComputedStyle(fd).display!=='none',fr.right<=W&&fr.left>W/2,fd.getAttribute('aria-label')];" +
  "out.empty=[document.querySelectorAll('.shell-sidebar .shell-prim-empty[aria-disabled=true]').length,document.querySelectorAll('.shell-tabbar .shell-prim-empty[aria-disabled=true]').length];" +
  "fd.click();setTimeout(function(){var q=document.querySelector('.shell-search-q');out.find=[app.classList.contains('shell-app-open'),getComputedStyle(document.querySelector('.shell-sidebar')).visibility==='visible',document.activeElement===q,!!q&&getComputedStyle(q.parentNode).display!=='none',!over()];" +
  "var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify(out);document.body.appendChild(s)},400)})},600)})},50)},400)},400)},50)})" +
  "</script></body></html>";
const appFile = path.join(dir, "app.html");
fs.writeFileSync(appFile, appHtml);
const appDom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=375,812",
  "--virtual-time-budget=10000", "--dump-dom", "file://" + appFile], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 64 * 1024 * 1024 });
const am = /<pre id="fit">([^<]*)<\/pre>/.exec(appDom), A = am ? JSON.parse(am[1].replace(/&quot;/g, '"')) : {};
const all = function (x) { return Array.isArray(x) && x.length > 0 && x.every(Boolean) };
ok("phone 375: app, the sidebar closed takes no width and nothing overflows", all(A.closed), A.closed);
ok("phone 375: app, the primitive of the active entry is marked, alone", JSON.stringify(A.cur) === JSON.stringify([LBL.prim_crm]), A.cur);
// a phone's bottom bar: Home, the primitives that hold a list and Activity, as the sidebar shows them, one tab on
ok("phone 375: app, a bottom tab bar of Home, the primitives that hold a list and Activity, at the screen's foot, 44 px or taller, one tab on",
  Array.isArray(A.tabs) && A.tabs[0] === 5 && A.tabs[1] === [LBL.overview_home, LBL.prim_crm, LBL.prim_spaces, LBL.prim_wiki, LBL.activity].join("|") && A.tabs[2] === 812 && A.tabs[3] === true && A.tabs[4] === 1, A.tabs);
ok("app: the body has no margin, and html and body wear the app's background (light)", !!A.doc && A.doc[0] === "0px" && A.doc[1] === "0px" && A.doc[2] && A.doc[3], A.doc);
ok("app: in dark, html wears the app's dark background", !!A.docDark && A.docDark[0] && A.docDark[1] === "rgb(20, 20, 20)", A.docDark);
ok("app: switching keeps the page on screen, dimmed, no bars yet", Array.isArray(A.pend) && A.pend[0] === true && A.pend[1] === 0 && A.pend[2] > 0, A.pend);
ok("app: the bars come only when the next page takes long", Array.isArray(A.pendLate) && A.pendLate[0] === 1 && A.pendLate[1] === false, A.pendLate);
ok("app: once drawn, nothing is left dimmed or busy", Array.isArray(A.pendDone) && A.pendDone[0] === false && A.pendDone[1] === 0 && A.pendDone[2] === null, A.pendDone);
ok("app: navigated twice, exactly one primitive is current, the last one's", Array.isArray(A.curTwice) && A.curTwice.length === 1 && A.curTwice[0] === LBL.prim_wiki, A.curTwice);
ok("app: no Group switcher is drawn", A.sw === 0, A.sw);
ok("app: no Collapse control anywhere", A.fold === 0, A.fold);
ok("app: every row carries its icon, 20 px, stroke only", !!A.icons && A.icons[0] === 5 && A.icons[1] && A.icons[1][0] === 20 && A.icons[1][1], A.icons);
ok("app: the muted icon reads at 3:1 or more on the sidebar, light and dark", !!A.icons && A.icons[1] && A.icons[1][2] >= 3 && A.iconsDark && A.iconsDark[2] >= 3, [A.icons, A.iconsDark]);
ok("phone 375: app, the top bar fits", Array.isArray(A.top) && A.top.length === 0, A.top);
ok("phone 375: app, the menu opens the sidebar over the page, focus in it, nothing overflows", all(A.open), A.open);
ok("phone 375: app, Esc closes the sidebar and focus goes back to the menu", all(A.shut), A.shut);
ok("phone 375: app, every chrome word is from the compiled words or the data", Array.isArray(A.words) && A.words.length === 0, A.words);
// the top bar's title (the last crumb, at the left, the crumbs hidden) and its search press on the right
ok("phone 375: top bar, the last crumb as a title at the left, clear of the search press, the crumbs hidden, a search press at the right", Array.isArray(A.title) && A.title[0] === record.name &&
   A.title.slice(1, 6).every(Boolean) && A.title[6] === LBL.search, A.title);
ok("phone 375: top bar's search opens the sidebar with its search box shown and focused", all(A.find), A.find);
ok("phone 375: a primitive with nothing under it is drawn neither in the sidebar nor in the tab bar", Array.isArray(A.empty) && A.empty[0] === 0 && A.empty[1] === 0, A.empty);

if (process.env.PHONE_KEEP) fs.readdirSync(dir).forEach(function (f) { fs.copyFileSync(path.join(dir, f), path.join(process.env.PHONE_KEEP, f)) });
fs.rmSync(dir, { recursive: true, force: true });
console.log("phone " + (failed ? "FAILED " + failed : "all passed"));
process.exit(failed ? 1 : 0);
