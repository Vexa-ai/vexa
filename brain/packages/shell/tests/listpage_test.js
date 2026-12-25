// node brain/packages/shell/tests/listpage_test.js · how the list page is drawn: one card of tabs (a .tc count each, the current one
// inverted), New view at the tab row's right, no recipe row (no Show / Group / Sort / Columns chips, no Change with agent), 32 px
// avatars by the row's own shape (shell_av from the view's avatar.shape, never a type name), outline pills, the last column muted,
// Copy ref on each row copying <ref_at>/<id>/view; under 900 px no header row and the middle columns in the meta line. Needs
// Playwright's headless_shell, as peoplefit_test.js.
const fs = require("fs"), os = require("os"), path = require("path");
const { execFileSync } = require("child_process");
const CW = require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");

const UI = path.resolve(__dirname, "../ui"), OPEN = path.resolve(__dirname, "../../../installer");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

// the list card's refs; no recipe
{
  const t = { sort: "-last_met", columns: [{ key: "name", label: "Person" }, { key: "company", label: "Company" }, { key: "last_met", label: "Last talked" }],
              tabs: [{ label: "All", href: "?t=p", on: "on" }], group: "on" };
  host.listRefsOf(t, { kind: "people", label: "People" });
  ok("refs: the list's view ref for New view, Copy ref on rows", t.add_view === "list:people" && t.rowref === "on", t);
  ok("no recipe, no edit ref (Change with agent) on the table", !("recipe" in t) && !("edit" in t), t);
  ok("host.recipeOf is gone", !("recipeOf" in host), null);
  const pg = host.listPage("People", [], Object.assign({}, t, { recipe: [{ label: "Show", value: "everything" }], edit: "list:people", columns: t.columns.map(function (c) { return Object.assign({ as: "text" }, c) }) }), null, "Everyone your calls and emails touched");
  const tk = pg.page.kids[pg.page.kids.length - 1];
  ok("listPage carries add_view and rowref to the table, never a recipe or an edit ref", tk.c === "table" && !("recipe" in tk.p) && !("edit" in tk.p) && tk.p.add_view === "list:people" && tk.p.rowref === "on", tk.p);
  const L = Object.assign({}, CW.WORDS.sentences, CW.LABELS);
  ok("the recipe's words are gone", ["recipe_show", "recipe_sort", "recipe_columns", "everything", "group_none", "group_day", "group_due", "change_with_agent"].every(function (k) { return !(k in L) }), null);
  ok("the type's own words are the sub line", pg.page.p.lede === "Everyone your calls and emails touched", pg.page.p);
  const src = fs.readFileSync(path.join(UI, "compose.js"), "utf8") + fs.readFileSync(path.join(UI, "host.js"), "utf8");
  ok("no type-name branch in the list card", !/(People|Companies|Company|Person)"\s*\?/.test(src.slice(src.indexOf("function listRefsOf"), src.indexOf("function listRefsOf") + 800)), null);
  ok("no recipe row in the code or the CSS", !/shell-vr|recipeRow|change_with_agent/.test(src) && !/shell-vr/.test(fs.readFileSync(path.join(UI, "shell.css"), "utf8")), null);
  const css = fs.readFileSync(path.join(UI, "shell.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""), rules = css.match(/[^{}]*\.shell-list-card[^{}]*\{[^{}]*\}/g) || [];
  const own = rules.filter(function (r) { return /#[0-9a-fA-F]{3,6}\b|rgba?\(/.test(r.slice(r.indexOf("{"))) });
  ok("the list card's CSS uses palette tokens only (no hex, no rgba)", rules.length > 10 && own.length === 0, own);
}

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
{ const comp = compiled.contract.components.table && compiled.contract.components.table.props;
  ok("the table component declares no recipe and no edit", comp && !("recipe" in comp) && !("edit" in comp) && "add_view" in comp && "rowref" in comp, comp && Object.keys(comp)); }
const bin = shell();
if (!bin) { ok("headless Chromium is here", false, "no Playwright headless_shell found: not run"); process.exit(1) }

const people = [];
for (let i = 0; i < 6; i++) people.push({ key: "0190aaaa-bbbb-7ccc-8ddd-00000000000" + i, name: "Person " + i, shell_sub: "Role " + i, shell_av: i % 2 ? "square" : "round",
  company: "Co " + i, stage: i % 2 ? "Lead" : "Customer", last_met: "3 days ago" });
const page = { v: "composition.v1", reads: { it: { call: "read", args: { key: { subject: true } } } }, page: { c: "frame", p: { title: "People", lede: "Everyone your calls and emails touched" }, kids: [
  { c: "table", p: { columns: [{ key: "name", label: "Person", as: "ref" }, { key: "company", label: "Company", as: "text" }, { key: "stage", label: "Stage", as: "chip" },
    { key: "last_met", label: "Last talked", as: "text" }], rows: { read: "it", of: "/fields/xs" }, sort: "-last_met", peek: "on",
    tabs: [{ label: "All", href: "?t=p", on: "on", count: "6" }, { label: "Enterprise", href: "?t=p&l=1", count: "2" }],
    add_view: "list:people", rowref: "on" } }] } };
const read = function (f) { return fs.readFileSync(path.join(UI, f), "utf8") };
const CHECK = function () {
  var c = document.querySelector(".shell-list-card"), out = { card: !!c };
  if (!c) return out;
  var cs = function (e, k) { return e ? getComputedStyle(e)[k] : null };
  var h1 = document.querySelector(".shell-head > .shell-title"); out.h1 = [cs(h1, "fontSize"), cs(h1, "fontWeight")];
  out.order = [].map.call(c.querySelectorAll(".shell-tabs, .shell-vr, table"), function (e) { return e.className.split(" ")[0] || e.tagName });
  out.tc = [].map.call(c.querySelectorAll(".shell-tab .shell-tc"), function (e) { return e.textContent });
  var on = c.querySelector(".shell-tab-on .shell-tc"), off = c.querySelector(".shell-tab:not(.shell-tab-on) .shell-tc");
  out.inverted = on && off && cs(on, "backgroundColor") !== cs(off, "backgroundColor") && cs(on, "color") !== cs(off, "color");
  var nv = c.querySelector(".shell-tabs > .shell-newview"); out.newview = nv ? [nv.textContent, nv.getAttribute("data-ref"), !!nv.querySelector("svg")] : null;
  out.chips = [].map.call(c.querySelectorAll(".shell-vr-chip"), function (e) { return [e.textContent, cs(e, "borderTopStyle")] });
  var ag = c.querySelector(".shell-vr-agent"); out.agent = ag ? [ag.textContent, ag.getAttribute("data-ref")] : null;
  out.av = [].map.call(c.querySelectorAll("td.shell-grid-ref .shell-avatar-x"), function (a) { return [a.getBoundingClientRect().width, cs(a, "borderTopLeftRadius")] });
  var pill = c.querySelector("td .shell-chip"); out.pill = pill ? [pill.getBoundingClientRect().height, cs(pill, "backgroundColor"), cs(pill, "borderTopStyle")] : null;
  var last = c.querySelector("td.shell-grid-last"), name = c.querySelector("td.shell-grid-ref"); out.lastMuted = last && name ? cs(last, "color") !== cs(name, "color") : false;
  var rb = c.querySelector("td.shell-row-ref .shell-row-copy"); out.rowref = rb ? [rb.textContent, rb.getAttribute("data-ref"), cs(rb.parentElement, "opacity")] : null;
  var th = c.querySelector("thead"); out.thead = th ? cs(th, "display") : null;
  var meta = c.querySelector("td.shell-row-meta"); out.meta = meta ? [cs(meta, "display"), meta.textContent] : null;
  out.wide = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  return out;
};
// New view pressed with a stand-in clipboard, then the copied pill and the press itself, 150 ms and 4.45 s later
const PRESS = function (o) {
  try { Object.defineProperty(navigator, "clipboard", { value: { writeText: function (t) { window.__copied = t; return Promise.resolve() } }, configurable: true }) } catch (e) { o.noclip = String(e) }
  var nv = document.querySelector(".shell-list-card .shell-tabs > .shell-newview"); if (nv) nv.click();
};
const AFTER = function () {
  var p = document.querySelector(".shell-cpt"), nv = document.querySelector(".shell-list-card .shell-tabs > .shell-newview"), sr = p && p.querySelector(".shell-cpt-sr");
  var cs = p ? getComputedStyle(p) : null, words = p && p.querySelector("span:not(.shell-cpt-sr)");
  return { copied: window.__copied || null, pill: !!p, said: sr ? sr.textContent : null, live: p ? [p.getAttribute("role"), p.getAttribute("aria-live"), p.getAttribute("aria-atomic"), p.getAttribute("aria-hidden")] : null,
    drawnHidden: words ? words.getAttribute("aria-hidden") : null, fixed: cs ? cs.position : null, box: p ? [p.offsetWidth, p.offsetHeight] : null, bg: cs ? cs.backgroundColor : null,
    press: nv ? nv.textContent : null, done: nv ? nv.classList.contains("shell-ref-done") : null };
};
function run(w, h) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "listmock-")), file = path.join(dir, "p.html");
  let html = "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
    "<style>body{margin:0}" + CW.COLORS_CSS + read("shell.css") + "</style></head><body class=shell-app><div id=out></div>" +
    "<script>" + read("words.js") + "</script><script>setWords(" + JSON.stringify(CW.WORDS) + "," + JSON.stringify(CW.ICONS) + ")</script>" +
    ["when.js", "drawable.js", "board.js", "tally.js", "statements.js", "sentences.js", "boxes.js", "pages.js", "compose.js"].map(function (f) { return "<script>" + read(f) + "</script>" }).join("") +
    "<script>var P=" + JSON.stringify(page) + ",C=" + JSON.stringify(compiled.contract) + ",R=" + JSON.stringify({ name: "People", fields: { xs: people } }) + ";" +
    "shellCompose.draw(document,P,C,{ask:function(c){return Promise.resolve(c==='read'?R:[R.fields])},href:function(k){return '?'+k}},'k')" +
    ".then(function(r){document.getElementById('out').appendChild(r.el);setTimeout(function(){var o=(__CHECK__)();(__PRESS__)(o);" +
    "setTimeout(function(){o.after=(__AFTER__)();setTimeout(function(){o.later=(__AFTER__)();var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify(o);document.body.appendChild(s)},4300)},150)},80)})" +
    ".catch(function(e){var s=document.createElement('pre');s.id='fit';s.textContent=JSON.stringify({err:String(e&&e.stack||e)});document.body.appendChild(s)})</script></body></html>";
  fs.writeFileSync(file, html.replace("__CHECK__", CHECK.toString()).replace("__PRESS__", PRESS.toString()).split("__AFTER__").join(AFTER.toString()));
  const dom = execFileSync(bin, ["--headless", "--disable-gpu", "--hide-scrollbars", "--window-size=" + w + "," + h, "--virtual-time-budget=6000", "--dump-dom", "file://" + file], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024, stdio: ["ignore", "pipe", "ignore"] });
  fs.rmSync(dir, { recursive: true, force: true });
  const m = /<pre id="fit">([^<]*)<\/pre>/.exec(dom);
  return m ? JSON.parse(m[1].replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")) : { err: "no result" };
}
const W = run(1400, 900);
ok("wide: drawn as one card", !W.err && W.card, W.err || W);
ok("wide: h1 26px 700", W.h1 && W.h1[0] === "26px" && W.h1[1] === "700", W.h1);
ok("wide: tabs, then the rows: no recipe row", JSON.stringify(W.order) === JSON.stringify(["shell-tabs", "shell-grid"]), W.order);
ok("wide: a .tc count on each tab, the current one inverted", JSON.stringify(W.tc) === '["6","2"]' && W.inverted, [W.tc, W.inverted]);
ok("wide: New view at the tab row with a plus glyph, the list's view ref", W.newview && W.newview[0] === CW.LABELS.ref_view && W.newview[1] === "@vexa/list:people/view" && W.newview[2], W.newview);
{ const A = W.after || {}, Z = W.later || {}, S = CW.WORDS.sentences, names = S.ref_agents.split(", ");
  ok("New view: a press copies a line carrying the list's view ref, never the bare ref", !!A.copied && A.copied.includes("ref @vexa/list:people/view") && A.copied !== "@vexa/list:people/view", A);
  ok("New view: the pill is the view intent's words, never Update's", A.said === S.ref_copied_view.replace("{agent}", names[names.length - 1]) && A.said === "Copied. Paste it to your agent to make a new view"
     && !/update this page/.test(A.said), A.said);
  ok("New view: the pill is drawn as the styled toast (fixed, 38px high, dark), not a plain line", A.pill && A.fixed === "fixed" && A.box && A.box[1] === 38 && A.box[0] > 200 && A.bg && !/rgba\(0, 0, 0, 0\)|transparent/.test(A.bg), A);
  ok("New view: role=status, aria-live polite, atomic; the drawn words aria-hidden, the plain sentence read once", JSON.stringify(A.live) === JSON.stringify(["status", "polite", "true", null]) && A.drawnHidden === "true", A);
  ok("New view: the press reads “Copied ✓” while the pill shows", A.press === CW.WORDS.sentences.ref_done && A.press === "Copied \u2713" && A.done === true, A.press);
  ok("New view: after 4 s the press reads New view again", Z.press === CW.LABELS.ref_view && Z.done === false, Z.press);
  ok("New view: the pill turns aria-hidden as it leaves (4.2 s)", Z.live && Z.live[3] === "true", Z.live); }
ok("wide: no recipe chips", W.chips && W.chips.length === 0, W.chips);
ok("wide: no Change with agent", W.agent === null, W.agent);
ok("wide: 32px avatars, round or rounded square by the row's own shape", W.av && W.av.length === 6 && W.av.every(function (a) { return a[0] === 32 }) && W.av[0][1] !== W.av[1][1], W.av);
ok("wide: a stage is a 22px pill, a tint of its colour, no outline", W.pill && Math.round(W.pill[0]) === 22 && !/rgba\(0, 0, 0, 0\)|transparent/.test(W.pill[1]) && W.pill[2] === "none", W.pill);
ok("wide: the last column muted", W.lastMuted, W);
ok("wide: Copy ref per row, hidden until hover, <ref_at>/<id>/view", W.rowref && W.rowref[0] === CW.LABELS.copy_ref && W.rowref[1] === "@vexa/0190aaaa-bbbb-7ccc-8ddd-000000000000/view" && W.rowref[2] === "0", W.rowref);
ok("wide: the header row shows", W.thead && W.thead !== "none", W.thead);
const N = run(390, 844);
ok("narrow: drawn", !N.err && N.card, N.err || N);
ok("narrow: no header row", N.thead === "none", N.thead);
ok("narrow: the middle columns in the meta line", N.meta && N.meta[0] === "block" && /Co 0/.test(N.meta[1]) && /3 days ago/.test(N.meta[1]), N.meta);
ok("narrow: nothing wider than the screen", N.wide <= 0, N.wide);
console.log(failed ? "listpage FAILED " + failed : "listpage all passed");
process.exit(failed ? 1 : 0);
