// node brain/packages/shell/tests/peoplefit_test.js · the People list in the 860 px card a 1280 px screen gives it: no column cut at the
// right edge (the table fits its card), a column empty in almost every row (Talks about) takes no width, a time sent as text (Last met) on
// one line, a role two lines before it is cut, headings in whole words. People and companies are invented.
// Needs Playwright's headless_shell (PLAYWRIGHT_BROWSERS_PATH or its cache folder); without it, says so and fails.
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

const roles = ["Keeps the orchard rota at Example Holdings and the north beds; also waters the long glasshouse on Sundays", "Founder & CEO, Example Ltd", "Looks after the tulips, the bulbs and the cold frames", "Second in charge of the pond, the hedges and the rose walk", "Grower"];
const people = [];
for (let i = 0; i < 20; i++) people.push({ key: "p" + i, name: ["Ana Example", "Ben Samples", "Cleo Sample Jr", "Dana Tests", "Eli Sample"][i % 5] + " " + i, shell_sub: roles[i % 5], shell_av: "round",
  company: i % 3 ? ["Example Ltd", "Example Holdings", "Sample Growers"][i % 3] : null, talks_about: i === 2 ? "tulips and hedges, the rose walk" : null, meetings: String(1 + i % 3),
  last_met: new Date(Date.UTC(2026, 11, 11 - i, 12, 30)).toISOString(), size: i % 2 ? "3 beds" : null, team_calls: i % 2 ? 12 : null, used: i % 2 ? "Yes" : null });
const page = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "People" }, kids: [
  { c: "table", p: { columns: [{ key: "name", label: "Person", as: "ref" }, { key: "company", label: "Company", as: "text" }, { key: "talks_about", label: "Talks about", as: "chip" },
    { key: "meetings", label: "Meetings", as: "text" }, { key: "last_met", label: "Last met", as: "text" }, { key: "size", label: "Size", as: "text" },
    { key: "team_calls", label: "Team meetings", as: "number" }, { key: "used", label: "Used lately", as: "text" }], rows: { read: "it", of: "/fields/xs" }, sort: "-last_met", peek: "on" } }] } };
const read = function (f) { return fs.readFileSync(path.join(UI, f), "utf8") };
const CHECK = function () {
  var t = document.querySelector("table"), box = t.parentElement, out = {};
  out.over = t.getBoundingClientRect().width - box.clientWidth;
  out.heads = [].map.call(t.querySelectorAll("thead th"), function (h) { return h.textContent.replace(/[^A-Za-z ]/g, "").trim() });
  out.whenLines = [].map.call(t.querySelectorAll("td[data-when]"), function (d) { var s = d.querySelector("span") || d; return Math.round(s.getBoundingClientRect().height / parseFloat(getComputedStyle(s).lineHeight || 18)) });
  var sub = t.querySelector("td.shell-grid-ref .shell-cell-sub"); out.subLines = sub ? Math.round(sub.getBoundingClientRect().height / parseFloat(getComputedStyle(sub).lineHeight)) : 0;
  out.broken = [].filter.call(t.querySelectorAll("thead th"), function (h) { var w = h.textContent.trim().split(/\s+/); var r = document.createRange(); r.selectNodeContents(h); return r.getClientRects().length > w.length + 1 }).map(function (h) { return h.textContent });
  return out;
};
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "peoplefit-")), file = path.join(dir, "p.html");
fs.writeFileSync(file, "<!doctype html><html class=shell-dark><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
  "<style>body{margin:0}" + CW.COLORS_CSS + read("shell.css") + "</style></head><body class=shell-app><div id=out style='width:860px'></div>" +
  "<script>" + read("words.js") + "</script><script>setWords(" + JSON.stringify(CW.WORDS) + "," + JSON.stringify(CW.ICONS) + ")</script>" +
  ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "compose.js"].map(function (f) { return "<script>" + read(f) + "</script>" }).join("") +
  "<script>var P=" + JSON.stringify(page) + ",C=" + JSON.stringify(compiled.contract) + ",R=" + JSON.stringify({ name: "People", fields: { xs: people } }) + ";" +
  "shellCompose.draw(document,P,C,{ask:function(c){return Promise.resolve(c==='read'?R:[R.fields])},href:function(k){return '?'+k}},'k')" +
  ".then(function(r){document.getElementById('out').appendChild(r.el);shellCompose.fit(r.el);setTimeout(function(){var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify((" + "__CHECK__" + ")());document.body.appendChild(s)},80)})" +
  ".catch(function(e){var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify({err:String(e&&e.stack||e)});document.body.appendChild(s)})</script></body></html>");
let html = fs.readFileSync(file, "utf8").replace('"__CHECK__"', "").replace("__CHECK__", CHECK.toString()); fs.writeFileSync(file, html);
const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=1280,900", "--virtual-time-budget=6000", "--dump-dom", "file://" + file], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 64 * 1024 * 1024 });
const m = /<pre id="fit">([^<]*)<\/pre>/.exec(dom), F = m ? JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")) : {};
ok("drawn", !F.err && Array.isArray(F.heads), F.err || F);
ok("the table fits its card: no column cut at the right edge", F.over <= 1, F.over);
ok("a column with a value in 1 row of 20 (Talks about) takes no width", F.heads && F.heads.indexOf("Talks about") < 0 && F.heads.length === 7, F.heads);
ok("a time sent as text (Last met) on one line", F.whenLines && F.whenLines.length > 0 && F.whenLines.every(function (n) { return n <= 1 }), F.whenLines);
ok("a role takes two lines before it is cut", F.subLines === 2, F.subLines);
ok("headings break between words only", F.broken && F.broken.length === 0, F.broken);
fs.rmSync(dir, { recursive: true, force: true });
console.log(failed ? "peoplefit FAILED " + failed : "peoplefit all passed");
process.exit(failed ? 1 : 0);
