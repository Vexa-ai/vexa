// node brain/packages/shell/tests/settingspage_test.js · Settings drawn again while it is open keeps its closed group “All data”:
// every page the sidebar does not list, New space and Edit sidebar on every draw, not only every second one. In headless Chromium at the desktop's, the tablet's and the phone's width. Also the hover, pressed and reduced-motion states
// of shell.css, as computed on the mounted Shell (the editor's rows light on hover, a button bar of the same class does not).
const fs = require("fs"), os = require("os"), path = require("path"), { execFileSync } = require("child_process");
const CW = require("./compiled.js"), UI = path.join(__dirname, "../ui"), read = (f) => fs.readFileSync(path.join(UI, f), "utf8");
let failed = 0;
const ok = (name, good, why) => { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++ };
const LONG = "Pages read by known visitors of the website in the last quarter of the year";
const E = (label, kind, under) => Object.assign({ label, pin: "shown", kind, package: "P" }, under ? { under } : {});
const model = { pins: "p", entries: [E("People", "Person", "crm"), E("Issues", "Issue"), E(LONG, "SitePage"), E("Plans", "Plan"),
  { label: "Settings", pin: "fixed", package: "Shell", list: "settings", last: true }], unpinned: [], hidden: [], groups: [] };
const html = "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'><style>" + CW.COLORS_CSS + read("shell.css") +
  "</style></head><body><div id=app></div><script>" + read("words.js") + "</script>" +
  ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "head.js", "compose.js", "sidebar.js"].map((f) => "<script>" + read(f) + "</script>").join("") +
  "<script>window.f=shellFrame.mount(document,document.getElementById('app'),{brain:{ask:function(){return Promise.resolve([])},search:function(){return Promise.resolve([])}},contract:{},model:" +
  JSON.stringify(model) + ",viewer:{id:'00000000-0000-4000-8000-000000000001',name:'Viewer'},write:function(){return Promise.resolve({})},words:" + JSON.stringify(CW.WORDS) + ",icons:" + JSON.stringify(CW.ICONS) +
  ",href:function(e){return '#'+e.label}})</script></body></html>";
const look = () => { const g = document.querySelector(".shell-set-pages"), seen = (q) => g ? [].filter.call(g.querySelectorAll(q), (e) => e.getClientRects().length).length : 0;
  if (!g) return { group: 0 };
  const d = g.querySelector("details"), was = d.open; d.open = true;
  const long = [].filter.call(g.querySelectorAll(".shell-fold-label"), (a) => a.textContent.length > 60)[0], cs = long && getComputedStyle(long);
  const o = { group: document.querySelectorAll(".shell-set-pages").length, open: was, pages: seen("a.shell-fold-label"), space: seen(".shell-side-ref"), edit: seen(".shell-edit-open-btn"),
    ellipsis: !!long && cs.display === "block" && cs.textOverflow === "ellipsis" && long.scrollWidth > long.clientWidth, side: [].filter.call(document.querySelectorAll(".shell-sidebar .shell-fold-item"), (e) => e.getClientRects().length).length };
  d.open = was; return o };
(async () => {
  let chromium; try { chromium = require(process.env.PLAYWRIGHT_MODULE || "playwright").chromium } catch (e) { ok("Playwright is here", false, "set PLAYWRIGHT_MODULE to a node_modules/playwright folder: not run"); process.exit(1) }
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "shell-settings-")), "p.html"); fs.writeFileSync(file, html);
  const b = await chromium.launch();
  for (const [w, h] of [[1440, 900], [820, 1180], [375, 812]]) {
    const p = await b.newPage({ viewport: { width: w, height: h } }), errs = []; p.on("pageerror", (e) => errs.push(e.message)); await p.goto("file://" + file); await p.waitForTimeout(200);
    const draws = [];
    for (let i = 0; i < 4; i++) {
      if (i === 3) await p.evaluate(() => { document.querySelector(".shell-set-pages details").open = true });
      await p.evaluate(() => window.f.settings()); await p.waitForTimeout(80); draws.push(await p.evaluate(look)) }
    const bad = draws.filter((d) => d.group !== 1 || d.pages !== 3 || d.space !== 1 || d.edit !== 1);
    ok(w + ": each of four draws has one group with its three pages, New space and Edit sidebar", draws.length === 4 && !bad.length && !errs.length, [draws, errs]);
    ok(w + ": closed at first, and a group left open stays open on the next draw", draws[0].open === false && draws[2].open === false && draws[3].open === true, draws.map((d) => d.open));
    ok(w + ": a long page name ends in an ellipsis", draws.every((d) => d.ellipsis), draws);
    ok(w + ": nothing under Settings in the sidebar", draws.every((d) => d.side === 0), draws);
    await p.close();
  }
  // hover, pressed and reduced motion, as the browser computes them (a bar shares the editor row's class: only the editor's rows light up)
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } }); await p.goto("file://" + file);
  await p.evaluate(() => window.f.settings()); await p.evaluate(() => { document.querySelector(".shell-set-pages details").open = true });
  await p.click(".shell-edit-open-btn"); await p.waitForSelector(".shell-edit-list > .shell-edit-row");
  await p.evaluate(() => { document.querySelector(".shell-app-content").insertAdjacentHTML("beforeend",
    '<div id=bar class=shell-edit-row><button id=go type=button>Continue</button></div><aside class="shell-dock shell-drawer shell-dock-foot" style="width:400px;height:100px;z-index:99"><button id=late type=button class="shell-pill shell-dock-latest">Latest</button></aside>') });
  const css = (q, k) => p.$eval(q, (e, k) => getComputedStyle(e)[k], k), row = ".shell-edit-list > .shell-edit-row", clear = "rgba(0, 0, 0, 0)";
  await p.hover("#go"); const bar = await css("#bar", "backgroundColor"); await p.hover(row); const li = await css(row, "backgroundColor");
  ok("hover: a button bar stays clear, an editor row lights", bar === clear && li !== clear, { bar, li });
  const at = await p.$eval("#bar", (e) => { const c = getComputedStyle(e); return [c.minHeight, c.padding, c.alignItems] });
  ok("a button bar keeps the row box it has always had", at.join("|") === "36px|2px 8px|center", at);
  const spot = (q) => p.$eval(q, (e) => { const r = e.getBoundingClientRect(); return [r.x, r.y] });
  for (const q of ["#go", "#late"]) {   // pressed: 1px lower, and a button centred by transform stays where it is across
    await p.hover(q); const up = await spot(q); await p.mouse.down(); const dn = await spot(q); await p.mouse.move(5, 5); await p.mouse.up();
    ok("pressed: " + q + " sits 1px lower, not sideways", dn[0] === up[0] && dn[1] === up[1] + 1, [up, dn]);
  }
  // the real onboarding page: a choice card lights on hover (the chosen one keeps its border); the self-host sections do not
  await p.click(".shell-edit-done"); await p.evaluate(() => { window.f.use(); document.querySelectorAll(".shell-use-card")[1].setAttribute("aria-pressed", "true") });
  const rest = [await css(".shell-use-card", "backgroundColor"), await css(".shell-use-card", "cursor"), await css(".shell-use-card[aria-pressed=true]", "borderTopColor")];
  await p.hover(".shell-use-card"); const card = [await css(".shell-use-card", "backgroundColor"), await css(".shell-use-card", "borderTopColor")];
  ok("hover: an onboarding card changes and stays unlike the chosen one", card[0] !== rest[0] && card[1] !== rest[2] && rest[1] === "pointer", { rest, card });
  await p.evaluate(() => window.f.selfhost()); const sec = "section.shell-use-card", sr = [await css(sec, "backgroundColor"), await css(sec, "cursor")];
  await p.hover(sec); const sh = await css(sec, "backgroundColor");
  ok("hover: a self-host section is not a button, no light, no pointer", sh === sr[0] && sr[1] !== "pointer", [sr, sh]);
  await p.evaluate(() => { document.querySelector(".shell-app-content").insertAdjacentHTML("beforeend", '<div id=pn class=shell-panel style="pointer-events:none"></div><i id=fl class=shell-flash></i>') });
  const dur = (q) => css(q, "animationDuration"), full = await dur("#pn"); await p.emulateMedia({ reducedMotion: "reduce" });
  ok("reduced motion: an animation is cut to nothing, the 3 s change flash keeps its time", parseFloat(full) > .1 && parseFloat(await dur("#pn")) < .001 && await dur("#fl") === "3s", [full, await dur("#pn"), await dur("#fl")]);
  await p.close();
  await b.close(); console.log(failed ? "settingspage FAILED " + failed : "settingspage all passed"); process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1) });
