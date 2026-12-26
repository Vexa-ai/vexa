// node brain/packages/shell/tests/tables_test.js · lists open as tables, not boards: a Flow list whose view declares a board (Calls' Actions,
// as its package compiles now, its board not asked for first) opens as its table on All, its stage column in words, each row peeked, with no Board | Table tabs; a view
// that asks for the board first (board.start: "board") still gets it, with its tabs. Needs the Calls package beside the Shell.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const path = require("path"), { execFileSync } = require("child_process");
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
// the Types and Kinds as the packages compile them now: never a copy
const OPEN = path.resolve(__dirname, "../../../installer");
const real = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "d = from_disk(PACKAGES, SAMPLES); out = {}",
  "for pk, k in (('calls', 'ActionPoint'),):",
  "    p = compile_package(d, pk); out[k] = {'type': json.loads(p['types/' + k + '.json']), 'kind': json.loads(p['kinds/' + k + '.json'])}",
  "print(json.dumps(out))"].join("\n")], { cwd: OPEN }));
const OP = "00000000-0000-4000-8000-0000000000aa";
// two more lists of the same shape: Plain declares its board and does not ask for it first; Pipe asks for it, with words for its two tabs
const like = () => ({ type: JSON.parse(JSON.stringify(real.ActionPoint.type)), kind: real.ActionPoint.kind });
real.Plain = like(); delete real.Plain.type.list_view.board.start;
real.Pipe = like(); Object.assign(real.Pipe.type.list_view.board, { start: "board", views: { board: "Board", table: "Table" } });
const RECS = {
  Plain: [{ id: "d1", body: JSON.stringify({ kind: "Plain", title: "Send the samples", stage: "todo", owner_name: "Ruth" }) },
          { id: "d2", body: JSON.stringify({ kind: "Plain", title: "Pick a seed size", stage: "done" }) }],
  ActionPoint: [{ id: "a1", body: JSON.stringify({ kind: "ActionPoint", title: "Send the deck", stage: "waiting", owner_name: "Ruth" }) }],
};
const finds = [];
const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u === "/v1/health") return j({ operator: OP });
  const m = /^\/v1\/nodes\?key=(type|kind)%3A([A-Za-z]+)/.exec(u);
  if (m && real[m[2]]) return j({ nodes: [{ id: m[1] + m[2], by: OP, vouched: true, body: JSON.stringify(real[m[2]][m[1]]) }] });
  if (u.startsWith("/v1/find?")) { finds.push(decodeURIComponent(u)); const k = /kind=([A-Za-z]+)/.exec(u); return j({ results: (RECS[k && k[1]] || []).map((x) => ({ id: x.id })), cursor: null }) }
  if (u.startsWith("/v1/nodes?ids=")) { const ids = decodeURIComponent(u.slice(14).split("&")[0]).split(",");
    const all = [].concat(...Object.values(RECS)); return j({ nodes: all.filter((x) => ids.indexOf(x.id) >= 0).map((x) => Object.assign({ by: OP, vouched: true, facts: [], links: [] }, x)), missing: [] }) }
  return j({ nodes: [], missing: [] }) };

(async () => {
  // Actions opens on its board (view.board.start "board"); Plain's board stays off, so the table checks run on it
  ok("Actions: its board is on", host.boardOn(real.ActionPoint.type.list_view) !== null);
  for (const [kind, label] of [["Plain", "Plain"]]) {
    const type = real[kind].type, view = type.list_view;
    ok(label + ": its view still declares a board", !!(view && view.board && typeof view.board.name === "string"), view && view.board);
    ok(label + ": the board is off", host.boardOn(view) === null);
    const brain = host.makeBrain(f, () => {});
    const b = await host.boardStart(brain, kind, null, undefined);
    ok(label + ": opened with no tab asked, it is a table on All, no stages read apart", b && b.all === true && !b.opn, b);
    const asked = await host.boardStart(brain, kind, null, "done");
    ok(label + ": a stage tab asked is that tab of the table, never the board", asked === null, asked);
    finds.length = 0;
    const pg = await brain.ofType(kind, null, null, "all");
    ok(label + ": the table's rows are every stage's", pg && pg.stage === "all" && finds.length === 1 && finds[0].indexOf('"path":"record.stage"') < 0 && pg.recs.length === RECS[kind].length, [pg && pg.stage, finds]);
    const cols = type.list_columns;
    const rows = pg.recs.map((rec) => host.tableRow(rec, kind, type, cols, view));
    const table = { sort: "", columns: cols.map((c, i) => ({ key: c, label: c, as: i === 0 ? "ref" : "text" })) };
    const page = host.listPage(label, rows, table, null, view.about, null, null, null, view.create, kind, host.listViews(view)).page;
    const tk = (function find(n) { return n && n.c === "table" ? n : (n && n.kids || []).map(find).filter(Boolean)[0] })(page);
    ok(label + ": draws a table, not a board", !!tk && page.p.board !== "on" && JSON.stringify(page).indexOf('"c":"board"') < 0, page);
    ok(label + ": no Board | Table tabs", !page.p.tabs, page.p.tabs);
    ok(label + ": each row opens beside the list (peek)", tk && tk.p.peek === "on", tk && tk.p);
    const sw = view.labels && view.labels.stage, r0 = rows[0];
    ok(label + ": the stage column says the stage in words", cols.indexOf("stage") >= 0 && sw && r0.stage === sw[JSON.parse(pg.recs[0].body).stage], r0);
  }
  // a view that asks for its board first still opens as the board, with its tabs
  const pv = real.Pipe.type.list_view, brain = host.makeBrain(f, () => {});
  ok("a view with board.start board: the board is on", host.boardOn(pv) === pv.board);
  const b = await host.boardStart(brain, "Pipe", null, undefined);
  ok("it reads its open stages apart, for the board", b && Array.isArray(b.opn) && b.opn.indexOf("todo") >= 0 && b.opn.indexOf("done") >= 0, b);
  const bp = host.boardPage("Pipeline", b.flow, RECS.Plain, pv.board, "Pipe", {}, {}, null, "Pipe", null, pv.create, {}, {});
  ok("it draws the board", bp.page.p.board === "on", bp.page.p);
  ok("with its Board | Table tabs", (bp.page.p.tabs || []).map((t) => t.label).join("|") === pv.board.views.board + "|" + pv.board.views.table, bp.page.p.tabs);
  ok("its table carries the tabs back to the board", JSON.stringify(host.listViews(pv)) === JSON.stringify(pv.board.views));
  console.log(fails ? fails + " failed" : "tables all passed"); process.exit(fails ? 1 : 0);
})();
