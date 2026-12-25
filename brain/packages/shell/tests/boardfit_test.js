/* node brain/packages/shell/tests/boardfit_test.js · a board drawn with shell.css in a headless Chromium, at 1280 and 390 px: the owner tabs stay
 * on one row and the page never scrolls sideways; a stage with nothing in it takes a narrow column (1280) or one small label (390),
 * so the stages with cards get the room; a card puts its owner and its moment on one line. The board is the DOM compose.js draws,
 * written out by hand.
 * Needs Playwright's headless_shell (PLAYWRIGHT_BROWSERS_PATH or ~/Library/Caches/ms-playwright); without it, says so and fails. */
const fs = require("fs"), os = require("os"), path = require("path");
const { execFileSync } = require("child_process");

const UI = path.resolve(__dirname, "../ui");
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
const bin = shell();
if (!bin) { console.log("FAIL no headless Chromium (Playwright's chromium_headless_shell)"); process.exit(1); }

const card = function (title, who, at, done) {
  return '<li><div class="shell-ref-card shell-ref-movable' + (done ? ' shell-ref-final shell-ref-struck' : '') + '"><a class="shell-ref-name" href="#">' + title + '</a>' +
    '<span class="shell-person"><span class="shell-av shell-av-named" aria-hidden="true">' + who[0] + '</span><span>' + who + '</span></span>' +
    '<span class="shell-ref-moment"><a href="#">' + at + '</a></span>' +
    (done ? '' : '<div class="shell-ref-moves"><button class="shell-ref-move shell-ref-move-main" type="button">Accept</button><button class="shell-ref-move" type="button">Dismiss</button></div>') +
    '</div></li>';
};
const LONG = "Weekly planning call of Ruth and Leo with Example Ltd, a title kept long for long titles · 30:00";
const lane = function (n, title, cards, empty) {
  return '<section class="shell-section shell-section-plain shell-n' + n + '"><h2 class="shell-title">' + title + '<span class="shell-count">' + cards.length + '</span></h2>' +
    (cards.length ? '<ul class="shell-ref-cards">' + cards.join("") + '</ul>' : '<ul class="shell-refs"><li class="shell-empty">' + empty + '</li></ul>') + '</section>';
};
const owners = ["Everyone", "Ana Example", "Ben Example", "Cleo Example", "Anna Example", "Ana", "Anaa Example", "Anna Someone-Longname"];
const html = "<!doctype html><html><head><meta name=viewport content='width=device-width'><style>" + fs.readFileSync(path.join(UI, "shell.css"), "utf8") + "</style></head><body>" +
  '<div class="shell-app"><main class="shell-app-content"><div><article class="shell-frame shell-solo shell-board-frame">' +
  '<header class="shell-head"><h1 class="shell-title">Actions</h1><p class="shell-lede">Action points from your meetings</p>' +
  '<nav class="shell-tabs shell-head-tabs">' + owners.map(function (o, i) { return '<a class="shell-tab"' + (i ? "" : ' aria-current="page"') + ' href="#">' + o + '<span class="shell-count">' + (i + 1) + '</span></a>' }).join("") + '</nav></header>' +
  '<div class="shell-main">' +
  lane(0, "Suggested", [card("Propose “a title long enough to take three lines of a narrow card” to Ben as a topic for the next example call", "Ana", LONG), card("Write the example report", "Ana Example", LONG)]) +
  lane(1, "To do", [], "Nothing to do") + lane(2, "Waiting on others", [], "Nobody owes you anything") +
  lane(3, "Done", [card("Follow up with Ben on the example project", "Anna Example", LONG, true)]) +
  '</div></article></div></main></div>' +
  "<script>setTimeout(function(){var d=document.documentElement,r=function(e){return e.getBoundingClientRect()},q=function(s){return document.querySelector(s)};" +
  "var tabs=q('.shell-head-tabs'),secs=[].slice.call(document.querySelectorAll('.shell-main > .shell-section')),c=q('.shell-n0 .shell-ref-card'),done=q('.shell-n3 .shell-ref-card');" +
  "var o={over:d.scrollWidth-d.clientWidth,tabsH:Math.round(r(tabs).height),tabH:Math.round(Math.max.apply(null,[].map.call(tabs.children,function(t){return r(t).height}))),tabsW:Math.round(r(tabs).width),mainW:Math.round(r(q('.shell-main')).width),w:secs.map(function(s){return Math.round(r(s).width)}),h:secs.map(function(s){return Math.round(r(s).height)})," +
  "meta:Math.abs(r(c.querySelector('.shell-person')).top-r(c.querySelector('.shell-ref-moment')).top)<8,momentIn:r(c.querySelector('.shell-ref-moment')).right<=r(c).right+0.5," +
  "check:!done.querySelector('input')&&getComputedStyle(done.querySelector('.shell-ref-name')).textDecorationLine==='line-through'};" +
  "var p=document.createElement('pre');p.id='fit';p.textContent=JSON.stringify(o);document.body.appendChild(p)},50)</script></body></html>";
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "boardfit-")), file = path.join(dir, "b.html");
fs.writeFileSync(file, html);
function at(w) {
  const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + w + ",900", "--virtual-time-budget=3000", "--dump-dom", "file://" + file],
    { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
  const m = /<pre id="fit">([^<]*)<\/pre>/.exec(dom);
  return m ? JSON.parse(m[1].replace(/&quot;/g, '"')) : {};
}
const D = at(1280), P = at(390);
ok("1280: the page never scrolls sideways, however many owners", D.over === 0, D);
ok("1280: the owner tabs are one row, as wide as the board", D.tabsH > 0 && D.tabsH <= D.tabH * 1.6 && D.tabsW <= D.mainW + 1, [D.tabsH, D.tabH, D.tabsW, D.mainW]);
ok("1280: an empty stage is a narrow column; the stages with cards are wider", D.w && D.w[1] <= 150 && D.w[2] <= 150 && D.w[0] >= 240 && D.w[3] >= 240, D.w);
ok("1280: a card's owner and moment share one line, the moment cut inside the card", D.meta === true && D.momentIn === true, [D.meta, D.momentIn]);
ok("1280: a done card has no checkbox, its name struck through", D.check === true, D.check);
ok("390: the page never scrolls sideways", P.over === 0, P);
ok("390: the owner tabs are one row", P.tabsH > 0 && P.tabsH <= P.tabH * 1.6, [P.tabsH, P.tabH]);
ok("390: the stages with cards take the full width", P.w && P.w[0] >= P.mainW - 1 && P.w[3] >= P.mainW - 1, [P.w, P.mainW]);
ok("390: an empty stage is one small label, not a block", P.h && P.h[1] <= 32 && P.h[2] <= 32 && P.w[1] < P.mainW / 2, [P.w, P.h]);
ok("390: a card's owner and moment share one line, the moment cut inside the card", P.meta === true && P.momentIn === true, [P.meta, P.momentIn]);
fs.rmSync(dir, { recursive: true, force: true });
console.log(failed ? "boardfit FAILED " + failed : "boardfit all passed");
process.exit(failed ? 1 : 0);
