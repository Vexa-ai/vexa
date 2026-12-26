/* node brain/packages/shell/tests/foot_test.js · an Entry's view.foot: a quiet line under its list. A string, or {text, at, dated}:
 *   dated (with {at}) is said only once a row has the at field, {at} its latest day. load.py refuses a bad foot. Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");
const path = require("path");
const { execFileSync } = require("child_process");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const F = { at: "counted_at", dated: "Numbers from {at}.", text: "No letter has been sent yet." };
const rows = [{ key: "a", title: "A", counted_at: "2026-12-10T09:00:00Z" }, { key: "b", title: "B", counted_at: "2026-12-12T08:00:00Z" }, { key: "c", title: "C" }];
const day = shellWhen.day("2026-12-12T08:00:00Z");
ok("footOf: the dated part says the latest day a row has, then the text", host.footOf(F, rows) === "Numbers from " + day + ". No letter has been sent yet.", host.footOf(F, rows));
ok("footOf: no row has the field yet: only the text, no made-up date", host.footOf(F, [{ key: "c" }]) === "No letter has been sent yet.", host.footOf(F, [{ key: "c" }]));
ok("footOf: a plain string is said as it is; nothing, none", host.footOf("Just this.", rows) === "Just this." && host.footOf(null, rows) === null && host.footOf({}, rows) === null);

const table = { columns: [{ key: "title", label: "Who", as: "ref" }, { key: "counted_at", label: "Counted", as: "text" }], sort: "" };
const pg = host.listPage("Letters", rows, table, null, null, null, null, null, null, "Letter", null, null, F);
const kids = pg.page.kids, ti = kids.findIndex((k) => k.c === "table"), ft = kids[ti + 1];
ok("listPage: the foot comes right under the list, as a bare section's text", ft && ft.c === "section" && ft.p.look === "bare" && ft.kids[0].c === "text" && ft.kids[0].p.value === host.footOf(F, rows), ft);
// live: a row holds only its columns, so the date comes from the records' own fields
const colsOnly = rows.map((r) => ({ key: r.key, title: r.title })), recFields = rows.map((r) => ({ kind: "Letter", title: r.title, counted_at: r.counted_at }));
const pg2 = host.listPage("Letters", colsOnly, table, null, null, null, null, null, null, "Letter", null, null, F, recFields);
const ft2 = pg2.page.kids[pg2.page.kids.findIndex((k) => k.c === "table") + 1];
ok("listPage: rows without the at field, records with it: the day still comes, from the records", ft2 && ft2.kids[0].p.value === "Numbers from " + day + ". No letter has been sent yet.", ft2 && ft2.kids[0].p.value);
ok("listPage: no foot, nothing under the list", host.listPage("Letters", rows, table, null, null, null, null, null, null, "Letter", null, null).page.kids.every((k) => k.c !== "section"));

(async function () {
  const shell = require("../ui/compose.js");
  const { contract } = JSON.parse(execFileSync("python3", ["-c", [
    "import sys, json; sys.path.insert(0, 'pkg/tests')",
    "from where import PACKAGES, SAMPLES",
    "from pkg.disk import from_disk",
    "from pkg.compiler import compile_package",
    "print(json.dumps({'contract': json.loads(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'])}))"].join("\n")],
    { cwd: path.resolve(__dirname, "../../../installer") }));
  ok("compose's check takes the list page", shell.check(pg, contract).length === 0, shell.check(pg, contract));

  // load.py: view.foot
  const got = JSON.parse(execFileSync("python3", ["-c", [
    "import sys, json; sys.path.insert(0, 'pkg/tests')",
    "from where import PACKAGES, SAMPLES",
    "from pkg.disk import from_disk",
    "from pkg.compiler import compile_package",
    "base = from_disk(PACKAGES, SAMPLES)",
    "ENTRY = 'class AgentJobsEntry(Entry):'",
    "def with_view(view):",
    "    def f(n):",
    "        fs = base(n)",
    "        if n != 'jobs' or fs is None: return fs",
    "        fs = dict(fs); at = [k for k in fs if k.endswith('.py') and ENTRY in (fs[k].decode() if isinstance(fs[k], bytes) else fs[k])][0]",
    "        s = fs[at]; b = isinstance(s, bytes); s = s.decode() if b else s",
    "        i = s.index('    view = {\"about\": \"Work handed'); j = s.index('{', i); d = 0",   // the whole view dict, however many lines
    "        for k in range(j, len(s)):",
    "            d += {'{': 1, '}': -1}.get(s[k], 0)",
    "            if d == 0: break",
    "        s = s[:i] + '    view = ' + view + s[k + 1:]",
    "        fs[at] = s.encode() if b else s",
    "        return fs",
    "    return f",
    "out = {}",
    "for nm, v in {'foot text': '{\"foot\": \"No letter has been sent yet.\"}',",
    "              'foot dated': '{\"foot\": {\"at\": \"next\", \"dated\": \"Numbers from {at}.\", \"text\": \"None sent yet.\"}}',",
    "              'foot dated with no {at}': '{\"foot\": {\"at\": \"next\", \"dated\": \"Numbers.\"}}',",
    "              'foot at with no dated': '{\"foot\": {\"at\": \"next\"}}',",
    "              'foot another key': '{\"foot\": {\"text\": \"x\", \"look\": \"y\"}}',",
    "              'foot empty': '{\"foot\": \"\"}'}.items():",
    "    try: compile_package(with_view(v), 'jobs'); out[nm] = 'built'",
    "    except Exception as e: out[nm] = 'refused: ' + str(e)[:100]",
    "print(json.dumps(out))"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }).toString());
  ok("load.py: a foot as text, and dated with {at}, build", got["foot text"] === "built" && got["foot dated"] === "built", got);
  ok("load.py: refuses dated with no {at}, at with no dated, another key, and an empty foot",
     ["foot dated with no {at}", "foot at with no dated", "foot another key", "foot empty"].every((k) => /^refused/.test(got[k])), got);

  console.log(failed ? failed + " failed" : "foot all passed");
  process.exit(failed ? 1 : 0);
})();
