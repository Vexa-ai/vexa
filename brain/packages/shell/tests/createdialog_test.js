/* node brain/packages/shell/tests/createdialog_test.js · the create dialog (compose.js create), drawn by the Shell in headless
 * Chromium as a list's create dialog draws it: with no found/found_kind on the page there is no found row, so no hidden, nameless
 * press; with them its press is named (ShellWords create_found); Escape closes the dialog and the focus goes back to its press.
 * Needs Playwright: require("playwright") or PLAYWRIGHT_MODULE. */
const fs = require("fs"), os = require("os"), path = require("path"), { execFileSync } = require("child_process");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++ }
const pw = (function () { for (const t of ["playwright"].concat(process.env.PLAYWRIGHT_MODULE ? [path.resolve(process.env.PLAYWRIGHT_MODULE)] : [])) { try { return require(t) } catch (e) {} } return null })();
if (!pw) { ok("Playwright is here", false, "set PLAYWRIGHT_MODULE to a node_modules/playwright folder: not run"); process.exit(1) }
const UI = path.resolve(__dirname, "../ui"), OPEN = path.resolve(__dirname, "../../../installer"), CW = require("./compiled.js");
const contract = execFileSync("python3", ["-c", ["import sys; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "p = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']",
  "print(p if isinstance(p, str) else p.decode())"].join("\n")], { cwd: OPEN, encoding: "utf8" });
const js = function (f) { return "<script>" + fs.readFileSync(path.join(UI, f + ".js"), "utf8").replace(/<\/script/g, "<\\/script") + "</script>" };
// a list's create press, with every field the dialog may have
const create = { label: "New task", title: "New task", name_label: "Name", name_aria: "Task name", stage: "todo", stage_label: "Stage",
  stages: "todo=To do|doing=Doing", calls: "Meeting", calls_label: "From a call", calls_none: "None", calls_field: "meeting",
  places_kind: "Company", goes_label: "Company", place_none: "None", place_field: "company", place_name_field: "company_name",
  place_link: "103", log: "off", create: "Create task", cancel: "Cancel", kind: "Task" };
const page = function (extra) { return { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Tasks" }, kids: [{ c: "create", p: Object.assign({}, create, extra) }] } } };
const brain = "{write:function(){return Promise.reject(new Error('no'))},ofType:function(){return Promise.resolve({recs:[]})},whoami:function(){return Promise.resolve({})}," +
  "search:function(){return Promise.resolve([{id:'m1',body:{title:'Kickoff'}}])},about:function(){return Promise.resolve(null)},byId:function(){return Promise.resolve(null)},find:function(){return Promise.resolve([])}}";
const html = function (pg) { return "<!doctype html><html lang=en><head><meta charset=utf-8><style>" + CW.COLORS_CSS + fs.readFileSync(path.join(UI, "shell.css"), "utf8") + "</style></head><body><div id=app></div>" +
  ["words", "when", "drawable", "board", "tally", "statements", "sentences", "boxes", "pages", "compose", "sidebar"].map(js).join("") +
  "<script>var f=shellFrame.mount(document,document.getElementById('app'),{brain:" + brain + ",contract:" + contract + ",model:{pins:'p',groups:[],unpinned:[],hidden:[],entries:[{label:'Tasks',pin:'shown',kind:'Tasks',package:'Tasks',section:'',icon:'task'}]}" +
  ",viewer:{name:'Ruth'},active:'Tasks:Tasks',words:" + JSON.stringify(CW.WORDS) + ",icons:" + JSON.stringify(CW.ICONS) + ",href:function(){return '#'}});f.show(" + JSON.stringify(pg) + ",null,{label:'Tasks',href:'#'});</script></body></html>" };
(async function () {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "createdialog-")), b = await pw.chromium.launch(), errs = [];
  try {
    const at = async function (name, pg) { const f = path.join(dir, name + ".html"); fs.writeFileSync(f, html(pg)); const p = await b.newPage();
      p.on("pageerror", function (e) { errs.push(e.message) }); await p.goto("file://" + f); await p.waitForSelector(".shell-create > button", { timeout: 5000 }); return p };
    const p1 = await at("plain", page({}));
    ok("no found/found_kind: no found row, no nameless press", await p1.$$eval(".shell-create-found, .shell-create-found-b", function (x) { return x.length }) === 0);
    await p1.click(".shell-create > button");
    ok("the press opens the dialog, focus in its name", await p1.evaluate(function () { const d = document.querySelector(".shell-create-box"); return !d.hidden && document.activeElement === d.querySelector("input") }));
    await p1.keyboard.press("Escape");
    ok("Escape closes it", await p1.evaluate(function () { return document.querySelector(".shell-create-box").hidden }));
    ok("and the focus goes back to its press", await p1.evaluate(function () { const t = document.querySelector(".shell-create > button"); return !t.hidden && document.activeElement === t && t.getAttribute("aria-expanded") === "false" }));
    ok("every press in the page has a name", await p1.$$eval("main button", function (bs) { return bs.filter(function (x) { return !((x.textContent || "").trim() || x.getAttribute("aria-label")) }).length }) === 0);
    const p2 = await at("found", page({ found: "{n} calls mention it", found_kind: "Meeting" }));
    const lab = await p2.$eval(".shell-create-found-b", function (x) { return x.getAttribute("aria-label") }).catch(function () { return null });
    ok("found and found_kind: the found row, its press named from ShellWords", lab === CW.LABELS.create_found && !!lab, lab);
    await p2.click(".shell-create > button"); await p2.fill(".shell-create-box input[type=text]", "Larkfield review"); await p2.waitForTimeout(600);
    ok("a name with matches shows the row", await p2.evaluate(function () { const r = document.querySelector(".shell-create-found"); return !r.hidden && /1 calls/.test(r.textContent) }));
    await p2.keyboard.press("Escape");
    ok("Escape closes it and clears the row", await p2.evaluate(function () { return document.querySelector(".shell-create-box").hidden && document.querySelector(".shell-create-found").hidden && document.querySelector(".shell-create-box input").value === "" }));
    ok("no page errors", errs.length === 0, errs);
  } finally { await b.close() }
  console.log(failed ? failed + " FAILED" : "all ok"); process.exit(failed ? 1 : 0);
})().catch(function (e) { console.log("FAIL " + e.message); process.exit(1) });
