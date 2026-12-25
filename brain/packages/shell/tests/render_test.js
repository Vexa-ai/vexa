/* node brain/packages/shell/tests/render_test.js · the render check. Pages are drawn by compose.js with shell.css in a headless Chromium
 * at a phone (390×844) and a laptop (1280×900), and fail on: the page wider than the screen, anything past the right edge outside a
 * scroll box, a “·” that starts a line, a control alone on a line at under 60 % of its row, a label with no value, too few list rows on a
 * phone's first screen, a phone control under 44 px. All are DOM measures: no screenshots, no pixel diffs.
 * The pages: a Meetings-like list (grouped by day, planned rows with their switch, past rows with platform, time, length and
 * status), a page of boxes (figure and funnel) and a plan page. All names and figures are invented.
 * Needs Playwright's headless_shell, as phone_test.js. */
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
      for (const sub of fs.readdirSync(path.join(r, d))) { const bin = path.join(r, d, sub, "headless_shell"); if (fs.existsSync(bin)) return bin }
  }
  return null;
}
const compiled = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "S = from_disk(PACKAGES, SAMPLES)",
  "print(json.dumps({'contract': json.loads(compile_package(S, 'shell')['contracts/composition.v1/components.json'])}))"].join("\n")], { cwd: OPEN }));
const CW = require("./compiled.js");
const bin = shell();
if (!bin) { ok("headless Chromium is here", false, "no Playwright headless_shell found: not run"); process.exit(1) }

// ── the Meetings-like list: planned and past rows, some with no length, some with a long title
const H = 3600e3, at = function (h) { return new Date(Date.now() + h * H).toISOString() };
const meetings = [];
[[26, "Larkfield Planning - Weekly", "Zoom"], [50, "call between Dana Example and Ivan Sample", "Google Meet"], [51, "Example × Sample · demo", "Google Meet"],
 [53, "Priority between Dana Example and Ana Example, a title long enough to need two lines on a phone", "Google Meet"], [74, "Garden Layout Framework Working Session", "Zoom"]]
  .forEach(function (m, i) { meetings.push({ key: "u" + i, title: m[1], shell_sub: m[2], status: "Scheduled", shell_next: "on", shell_from: at(m[0]), started_at: at(m[0]), shell_rev: 1, shell_switch: "bots_join", shell_on: i === 4 ? "off" : "on" }) });
meetings.forEach(function (m, i) { if (m.shell_switch) m.brief = i === 1 ? "Brief ready" : "Not yet" });   // a chip beside the switch
[[-14, "Example × Sample · colours and sizes", "Google Meet", ""], [-38, "Example × Sample · colours and sizes", "Google Meet", "42:10"],
 [-62, "Example × Hazel Circle — follow-up", "Google Meet", "8:00"], [-86, "call between Dana Example and Ben Sample", "Google Meet", "39:00"],
 [-110, "call between Dana Example and Tom Weller", "Google Meet", "0:50"], [-134, "Weekly", "Zoom", "1:00:00"], [-158, "Design review", "Teams", "25:00"]]
  .forEach(function (m, i) { meetings.push({ key: "p" + i, title: m[1], shell_sub: m[2], status: i === 5 ? "Failed" : "Completed", started_at: at(m[0]), shell_day: at(m[0]), length: m[3] }) });
const listPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "Meetings", lede: "Vexa joins every call with a video link. Switch one off to skip it." }, kids: [
  { c: "table", p: { columns: [{ key: "title", label: "Title", as: "ref" }, { key: "started_at", label: "Started", as: "when" }, { key: "brief", label: "Brief", as: "chip" }, { key: "status", label: "Status", as: "chip", usual: "Completed" }, { key: "length", label: "Length", as: "number" }],
    rows: { read: "it", of: "/fields/xs" }, live: "on", next: "on", group: "on", period: "on", filters: "status" } }] } };
const boxPage = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "Guests", lede: "Who was invited, who came and who stayed." }, kids: [
  { c: "text", p: { value: "Where do invited guests drop off before they come? The funnel's own drawing is checked in pages_test; here, that a page of words and sections fits." } }] } };
// the funnel as boxes.js draws it: markup only, since shell.css is what is checked
// a box's sentence with its History open, as sentences.js draws it: History beside the sentence, the log a full row under it
const SAYS = '<section class="shell-box"><div class="shell-says"><div class="shell-says-head"><button class="shell-says-history" type="button">History</button></div>' +
  '<p class="shell-says-text">So ask those who came the most often what changed, before they stop for good.</p>' +
  '<ol class="shell-says-log"><li><time class="shell-says-when">12 Dec, 11:00</time><span class="shell-says-mark shell-says-new">Written</span><span class="shell-says-words">So ask those who came the most often what changed.</span></li>' +
  '<li><time class="shell-says-when">11 Dec, 09:00</time><span class="shell-says-mark shell-says-new">Written</span><span class="shell-says-words">Ask the quiet ones why they stopped.</span></li></ol></div></section>';
const FUNNEL = '<section class="shell-box"><div class="shell-box-head"><div class="shell-box-words"><h3 class="shell-box-title"><span class="shell-box-name">Invited in the last 30 days</span></h3>' +
  '<p class="shell-box-why">Invited, then came once, then came back twice, then hosted.</p></div></div><div class="shell-box-part shell-box-part-funnel" data-shape="funnel"><div class="shell-box-body"><div class="shell-funnel">' +
  '<div class="shell-seg shell-funnel-as" role="group"><button class="shell-seg-b shell-seg-on" type="button">People</button><button class="shell-seg-b" type="button">%</button></div><ol class="shell-funnel-steps">' +
  '<li class="shell-funnel-step"><span class="shell-funnel-k">Invited</span><b class="shell-funnel-n">500</b><span class="shell-funnel-bar"><i style="width:100%"></i></span><span class="shell-funnel-was">450 the month before</span></li>' +
  '<li class="shell-funnel-drop shell-funnel-amber"><span>250 never came once</span><button class="shell-ref-move shell-ref-move-quiet" type="button">Write them</button></li>' +
  '<li class="shell-funnel-step"><span class="shell-funnel-k">Came once</span><b class="shell-funnel-n">250</b><span class="shell-funnel-bar"><i style="width:50%"></i></span><span class="shell-funnel-was">200 the month before</span></li>' +
  '<li class="shell-funnel-drop"><span>50 came once and found no free seat</span><button class="shell-ref-move shell-ref-move-quiet" type="button">See who they are</button></li>' +
  '<li class="shell-funnel-step"><span class="shell-funnel-k">Came back twice</span><b class="shell-funnel-n">200</b><span class="shell-funnel-bar"><i style="width:40%"></i></span><span class="shell-funnel-was">150 the month before</span></li>' +
  '<li class="shell-funnel-step shell-funnel-none"><span class="shell-funnel-k">Host</span><span class="shell-funnel-cant">Can\u2019t check \u00b7 no source yet</span></li></ol></div></div></div></section>';
const pages = { meetings: { page: listPage, rec: { name: "Meetings", fields: { xs: meetings } } }, words: { page: boxPage, rec: { name: "Guests", fields: {} } },
  funnel: { page: boxPage, rec: { name: "Guests", fields: {} }, markup: FUNNEL },
  says: { page: boxPage, rec: { name: "Keep", fields: {} }, markup: SAYS } };

// a plan page: a progress line late past its finish-by, Updated beside it; a written table of ten columns
const ago = function (m) { return new Date(Date.now() - m * 6e4).toISOString() };
const planRows = []; for (let i = 0; i < 32; i++) planRows.push({ key: "s" + i, name: i === 6 ? "Beds · Every planted bed has its own label (seed, colour, why), and a lost label is written again the same day" : "Bed " + i, stage: i < 6 ? "done" : i < 18 ? "working" : "waiting", order: String(i), finish_by: i === 6 ? ago(180) : undefined });
const mdCols = ["Bed", "Who", "Check (second pair)", "Due", "Goes to", "Rows", "Depends on", "Late?", "Notes", "Owner"];
const md = "| " + mdCols.join(" | ") + " |\n|" + mdCols.map(function () { return "---" }).join("|") + "|\n" +
  "| 12 (front beds + inner rows) | gardener 3 | Planting checks the layouts (Seeds: kinds only) | 13:10 | sheds 1, 2, 7 | 4, 6, 9, 14, 17; legend | 1, 2; seed samples first | no | labels written by noon; water and mulch at 08:00 | Greenhouse |\n";
const planPage = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "A plan for every bed" }, kids: [
  { c: "progress", p: { rows: planRows.map(function (r) { return Object.keys(r).reduce(function (o, k) { if (r[k] !== undefined) o[k] = r[k]; return o }, {}) }), updated: [{ at: ago(5) }] } },
  { c: "text", p: { value: "Who does what, and when it is due:\n\n" + md } },
  { c: "section", p: { title: "What happened" }, kids: [{ c: "checklist", p: { items: [{ key: "f1", title: "Seed order 1 placed", stage: "done", at: ago(20) },
    { key: "f2", title: "Layout 5 agreed, the front bed", stage: "done", at: ago(60 * 26) }, { key: "f3", title: "Labels agreed", stage: "done", at: ago(60 * 50) }] } }] }] } };
// a list with a search and one pick: the pick is never left alone on a line under the search
const onePick = JSON.parse(JSON.stringify(listPage)); delete onePick.page.kids[0].p.filters;
pages.meetings1 = { page: onePick, rec: { name: "Meetings", fields: { xs: meetings } } };
pages.plan = { page: planPage, rec: { name: "Plan", fields: {} } };
// the checks, in the page: each a list of what failed it
const CHECK = function (W, Hh) {
  var main = document.getElementById("out"), out = {};
  var vis = function (e) { var r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" };
  var inScroll = function (e) { for (var p = e.parentElement; p && p !== document.body; p = p.parentElement) { var o = getComputedStyle(p).overflowX; if (o === "auto" || o === "scroll" || o === "hidden") return true } return false };
  var name = function (e) { return e.tagName.toLowerCase() + "." + String(e.getAttribute("class") || "").split(" ")[0] + ":" + String(e.textContent || "").trim().slice(0, 24) };
  var all = [].slice.call(main.querySelectorAll("*")).filter(vis);
  out.wider = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  out.past = all.filter(function (e) { return e.getBoundingClientRect().right > W + 1 && !inScroll(e) }).slice(0, 4).map(name);
  // spilling: a control or a box past its parent's right edge, when no box between them scrolls or clips
  out.spill = all.filter(function (e) { if (!/^(INPUT|SELECT|BUTTON|TABLE|SECTION|ARTICLE|UL|OL|FORM)$/.test(e.tagName) || inScroll(e)) return false;
    var p = e.parentElement; while (p && p !== document.body && getComputedStyle(p).display === "contents") p = p.parentElement; if (!p || p === document.body) return false;   /* a box-less parent (display: contents) is not the edge */
    if (/^(absolute|fixed)$/.test(getComputedStyle(e).position) && +getComputedStyle(e).zIndex > 0) return false;   /* an overlay (an open list over a chart) lies over the page by design */ var r = e.getBoundingClientRect(), q = p.getBoundingClientRect(); return r.right > q.right + 1 }).slice(0, 4).map(name);
  var st0 = document.querySelector(".shell-says-text"), lg0 = document.querySelector(".shell-says-log"); if (st0 && lg0) out.says = [Math.round(st0.getBoundingClientRect().width), Math.round(lg0.getBoundingClientRect().width)];
  // the parts of a progress line never drawn over each other (“by 12 Dec, 09:15 · late” over “Updated 5 min ago”)
  out.collide = [].filter.call(document.querySelectorAll(".shell-progress-count, .shell-progress-by, .shell-progress-late, .shell-progress-updated"), function (a, i, l) {
    var r = a.getBoundingClientRect(); if (!r.width) return false;
    return [].some.call(l, function (b, j) { var q = b.getBoundingClientRect(); return j !== i && q.width && r.left < q.right - 1 && q.left < r.right - 1 && r.top < q.bottom - 1 && q.top < r.bottom - 1 }) }).slice(0, 4).map(name);
  out.overlap = [].filter.call(document.querySelectorAll("tr"), function (tr) { var cs = [].filter.call(tr.children, function (td) { var r = td.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(td).display !== "none" }).map(function (td) { return td.getBoundingClientRect() });
    return cs.some(function (a, i) { return cs.some(function (b, j) { return j > i && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1 }) }) }).slice(0, 4).map(name);
  out.dots = all.filter(function (e) { var c = getComputedStyle(e, "::before").content; if (!/·/.test(c)) return false;
    var r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect(), cs = getComputedStyle(e.parentElement); return r.left - p.left - parseFloat(cs.paddingLeft) < 6 }).slice(0, 4).map(name);
  out.lone = [].slice.call(main.querySelectorAll("input:not([type=checkbox]), select, .shell-filter-q, .shell-filters > button")).filter(vis).filter(function (e) {
    var r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect(); if (r.width > 0.6 * p.width) return false;
    return ![].some.call(e.parentElement.children, function (s) { if (s === e || !vis(s) || s.contains(e) || e.contains(s)) return false; var q = s.getBoundingClientRect(); return q.top < r.bottom - 4 && q.bottom > r.top + 4 });
  }).map(name);
  // words broken inside a word (“Em / ail / the / m”): a word wider than the box that holds it.
  // A long token (a link, an id: 24 characters or more) may break; a word never.
  var cv = document.createElement("canvas").getContext("2d");
  var texty = all.filter(function (e) { return [].some.call(e.childNodes, function (n) { return n.nodeType === 3 && n.textContent.trim() }) });
  out.broken = texty.filter(function (e) { var cs = getComputedStyle(e); if (cs.textOverflow === "ellipsis" && cs.whiteSpace === "nowrap" && cs.overflowX === "hidden") return false;   /* cut on one line with “…”, not broken */ cv.font = cs.fontWeight + " " + cs.fontSize + " " + cs.fontFamily;
    var box = e.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    var ls = parseFloat(cs.letterSpacing) || 0;
    return e.textContent.split(/\s+/).some(function (w) { return w.length > 1 && w.length < 24 && cv.measureText(w).width + ls * w.length > box + 2 }) }).slice(0, 4).map(name);
  var lines = function (e) {   // the text's own lines: its rendered line boxes, not the box's height (a 44 px press is one line)
    var clip = Infinity; for (var a = e; a && a !== document.body; a = a.parentElement) if (getComputedStyle(a).overflowY === "hidden" || getComputedStyle(a).overflow === "hidden") clip = Math.min(clip, a.getBoundingClientRect().bottom);   // a clamped title's hidden lines are not drawn
    var tops = []; [].forEach.call(e.childNodes, function (n) { if (n.nodeType !== 3 || !n.textContent.trim()) return; var rg = document.createRange(); rg.selectNodeContents(n);
      [].forEach.call(rg.getClientRects(), function (q) { if (q.width > 0 && q.top < clip - 2 && !tops.some(function (t) { return Math.abs(t - q.top) < 3 })) tops.push(q.top) }) });
    return tops.length };
  // a narrow column: words of three or more squeezed into a box under 120 px, so they wrap
  // the width words wrap in: an inline element's is its block's (a wrapped span is only as wide as its longest line)
  var boxOf = function (e) { var b = e; while (b && getComputedStyle(b).display === "inline") b = b.parentElement; var cs = getComputedStyle(b);
    return b.getBoundingClientRect().width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) };
  out.narrow = texty.filter(function (e) { return e.textContent.trim().split(/\s+/).length >= 3 && boxOf(e) < 120 && lines(e) > 1 }).slice(0, 4).map(name);
  // a cell, a stage, a press or a chip: never more than three lines
  // a feed's times on one line, its rows on one column (never “11 Dec, 23:46” over two lines)
  var ats = [].slice.call(document.querySelectorAll(".shell-checklist-feed .shell-checklist-at")).filter(vis);
  out.feed = ats.filter(function (e) { return lines(e) > 1 }).map(name).concat(ats.length > 1 && ats.some(function (e) { return Math.abs(e.getBoundingClientRect().right - ats[0].getBoundingClientRect().right) > 1 }) ? ["rows on different columns"] : []);
  out.tall = texty.filter(function (e) { return e.closest("td, li, button, .shell-chip, .shell-fig") && !e.closest(".shell-text, .shell-text-long, .shell-box-why") && lines(e) > 3 }).slice(0, 4).map(name);
  out.bare = [].slice.call(main.querySelectorAll("td[data-label]")).filter(vis).filter(function (td) { var t = td.textContent.trim(); return !t || t === td.getAttribute("data-label") }).map(name);
  var rows = [].slice.call(main.querySelectorAll(".shell-grid tbody tr:not(.shell-grid-group):not(.shell-grid-heads):not(.shell-grid-none)")).filter(vis);
  out.rows = rows.length; out.firstScreen = rows.filter(function (r) { return r.getBoundingClientRect().bottom <= Hh }).length;
  out.rowLines = rows.map(function (r) { return Math.round(r.getBoundingClientRect().height) });
  out.small = W < 640 ? [].slice.call(main.querySelectorAll(".shell-filters input, .shell-filters select, .shell-filters button, .shell-filter-q, .shell-tabs a, .shell-tabs button")).filter(vis)
    .filter(function (e) { return e.getBoundingClientRect().height < 43.5 }).map(name) : [];
  out.meta = [].map.call(main.querySelectorAll("td.shell-row-meta"), function (t) { return vis(t) ? t.textContent : null }).filter(Boolean);
  out.chips = [].map.call(main.querySelectorAll("td[data-as=chip]"), function (t) { return vis(t) ? t.textContent.trim() : null }).filter(Boolean);
  return out;
};
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "shell-render-"));
const read = function (f) { return fs.readFileSync(path.join(UI, f), "utf8") };
function render(name, W, Hh) {
  const pg = pages[name];
  const html = "<!doctype html><html class=shell-dark><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
    "<style>body{margin:0}" + CW.COLORS_CSS + read("shell.css") + "</style></head><body class=shell-app><div id=out style='padding:0 16px'></div>" +
    "<script>" + read("words.js") + "</script><script>setWords(" + JSON.stringify(CW.WORDS) + "," + JSON.stringify(CW.ICONS) + ")</script>" +
    ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "compose.js"].map(function (f) { return "<script>" + read(f) + "</script>" }).join("") +
    "<script>var P=" + JSON.stringify(pg.page) + ",C=" + JSON.stringify(compiled.contract) + ",R=" + JSON.stringify(pg.rec) + ";" +
    "shellCompose.draw(document,P,C,{ask:function(c){return Promise.resolve(c==='read'?R:[R.fields])},href:function(k){return '?'+k},write:function(){return Promise.resolve({results:[{rev:2}]})}},'k')" +
    ".catch(function(e){var s=document.createElement('pre');s.id='err';s.textContent=String(e&&e.stack||e);document.body.appendChild(s)})" +
    ".then(function(r){if(!r)return;document.getElementById('out').appendChild(r.el);" + (pg.markup ? "var mk=document.createElement('div');mk.innerHTML=" + JSON.stringify(pg.markup) + ";r.el.appendChild(mk);" : "") + "shellCompose.fit(r.el);setTimeout(function(){" +
    "var s=document.createElement('pre');s.style.display='none';try{s.textContent=JSON.stringify((" + CHECK.toString() + ")(" + W + "," + Hh + "));s.id='fit'}catch(e){s.id='err';s.textContent=String(e&&e.stack||e)}document.body.appendChild(s)},50)})" +
    "</script></body></html>";
  const file = path.join(dir, name + W + ".html");
  fs.writeFileSync(file, html);
  if (process.env.RENDER_SHOTS) execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + W + "," + Hh, "--virtual-time-budget=10000",
    "--screenshot=" + path.join(process.env.RENDER_SHOTS, name + "-" + W + ".png"), "file://" + file], { stdio: "ignore" });
  const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + W + "," + Hh, "--virtual-time-budget=10000", "--dump-dom", "file://" + file],
    { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 64 * 1024 * 1024 });
  const m = /<pre id="fit"[^>]*>([^<]*)<\/pre>/.exec(dom), er = /<pre id="err">([^<]*)<\/pre>/.exec(dom);
  if (!m && !er && process.env.RENDER_DEBUG) console.log(dom.replace(/<script>[\s\S]*?<\/script>/g, "").replace(/<style>[\s\S]*?<\/style>/g, "").slice(0, 1500));
  if (er) console.log("  (" + name + " " + W + " threw: " + er[1].slice(0, 300) + ")");
  return m ? JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")) : null;
}
[[390, 844], [1280, 900]].forEach(function (s) {
  const W = s[0], tag = (W < 640 ? "phone " : "laptop ") + W + ": ";
  Object.keys(pages).forEach(function (name) {
    const f = render(name, s[0], s[1]);
    ok(tag + name + " is drawn", !!f, f);
    if (!f) return;
    ok(tag + name + " is never wider than the screen", f.wider <= 0, f.wider);
    ok(tag + name + ": nothing past the right edge outside a scroll box", f.past.length === 0, f.past);
    ok(tag + name + ": no control or box spills out of its parent", f.spill.length === 0, f.spill);
    ok(tag + name + ": no two cells of a row drawn over each other", f.overlap.length === 0, f.overlap);
    ok(tag + name + ": no two parts of a progress line drawn over each other", f.collide.length === 0, f.collide);
    ok(tag + name + ": a feed's times on one line, every row on one column", f.feed.length === 0, f.feed);
    if (name === "says") ok(tag + "says: the sentence keeps the width beside History; the log is a full row under it", f.says && f.says[0] > f.says[1] * 0.5 && f.says[1] > f.says[0], f.says);
    ok(tag + name + ": no “·” starts a line", f.dots.length === 0, f.dots);
    ok(tag + name + ": no control alone on a line", f.lone.length === 0, f.lone);
    ok(tag + name + ": no label without its value", f.bare.length === 0, f.bare);
    ok(tag + name + ": no word broken inside itself", f.broken.length === 0, f.broken);
    ok(tag + name + ": no words squeezed into a column under 120 px", f.narrow.length === 0, f.narrow);
    ok(tag + name + ": no cell, stage or press over three lines", f.tall.length === 0, f.tall);
    if (W < 640) ok(tag + name + ": controls are 44 px tall or more", f.small.length === 0, f.small);
    if (name !== "meetings") return;
    ok(tag + "meetings: every row is drawn", f.rows === meetings.length, f.rows);
    if (W < 640) {
      ok(tag + "meetings: five rows or more on the first screen", f.firstScreen >= 5, [f.firstScreen, f.rowLines]);
      ok(tag + "meetings: a row is two lines, three for a long title (under 90 px)", f.rowLines.every(function (h) { return h < 90 }), f.rowLines);
      ok(tag + "meetings: a past row's line is platform · time · length, no Length label, none when unknown",
        f.meta.some(function (t) { return /^Google Meet · .+ · 42 min$/.test(t) }) && f.meta.every(function (t) { return !/Length/.test(t) }) && f.meta.some(function (t) { return /^Google Meet · [^·]+$/.test(t) }), f.meta);
      ok(tag + "meetings: a usual status (Completed) is not said; another (Failed) is", f.chips.indexOf("Completed") < 0 && f.chips.some(function (c) { return /Failed/.test(c) }), f.chips);
    }
  });
});
if (process.env.RENDER_KEEP) fs.readdirSync(dir).forEach(function (f) { fs.copyFileSync(path.join(dir, f), path.join(process.env.RENDER_KEEP, f)) });
fs.rmSync(dir, { recursive: true, force: true });
console.log("render " + (failed ? "FAILED " + failed : "all passed"));
process.exit(failed ? 1 : 0);
