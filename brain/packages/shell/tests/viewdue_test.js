/* node brain/packages/shell/tests/viewdue_test.js · an Entry's own list view takes a due time and money:
 *   view.as {field: due | money}: that column is drawn as a due time or an amount, as a composed ui.table's;
 *   view.group "due": the rows owed by when (Late, Today, Tomorrow, Later), whatever the sort; a when field groups by day as before.
 * the installer's reader (installer/pkg/read) refuses a bad view.as, and a group "due" with no due column. Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");
const path = require("path");
const { execFileSync } = require("child_process");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const VIEW = { group: "due", as: { reply_by: "due", worth: "money" } };
ok("viewAs: a field the view names is due or money", host.viewAs(VIEW, "reply_by", 2, "text") === "due" && host.viewAs(VIEW, "worth", 3, "number") === "money");
ok("viewAs: the first column stays the row's link; others keep their own", host.viewAs({ as: { name: "money" } }, "name", 0, "ref") === "ref" && host.viewAs(VIEW, "title", 1, "text") === "text");
ok("viewAs: a word other than due or money is ignored", host.viewAs({ as: { x: "bold" } }, "x", 1, "text") === "text");
ok("viewGroup: due, whatever the sort", host.viewGroup(VIEW, null) === "due" && host.viewGroup(VIEW, "-at") === "due");
ok("viewGroup: a when field groups by day only while sorted by it, as before", host.viewGroup({ group: "started_at" }, "-started_at") === "on" && host.viewGroup({ group: "started_at" }, "title") === null && host.viewGroup(null, "x") === null);

// listPage hands the table its group and its columns' as, untouched, to compose.js
const table = { columns: [{ key: "title", label: "Title", as: "ref" }, { key: "reply_by", label: "Reply by", as: "due" }, { key: "worth", label: "Worth", as: "money" }], sort: "", group: "due" };
const pg = host.listPage("Letters", [{ key: "q1", title: "Answer Ruth", reply_by: new Date(Date.now() - 7200e3).toISOString(), worth: 120 }], table, null, null, null, null, null, null, "Question", null);
const t = pg.page.kids.filter((k) => k.c === "table")[0];
ok("listPage: the table keeps group due and each column's as", t && t.p.group === "due" && t.p.columns.map((c) => c.as).join() === "ref,due,money", t && t.p);

// compose.js takes the page as it is (it draws the due groups and money cells)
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

  // load.py: view.as and group due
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
    "for nm, v in {'due and money': '{\"group\": \"due\", \"as\": {\"next\": \"due\", \"role\": \"money\"}}',",
    "              'money alone': '{\"as\": {\"next\": \"money\"}}',",
    "              'as a word not due or money': '{\"as\": {\"next\": \"bold\"}}',",
    "              'as not a dict': '{\"as\": [\"next\"]}',",
    "              'as a bad field name': '{\"as\": {\"Next!\": \"due\"}}',",
    "              'group due with no due column': '{\"group\": \"due\", \"as\": {\"next\": \"money\"}}'}.items():",
    "    try: compile_package(with_view(v), 'jobs'); out[nm] = 'built'",
    "    except Exception as e: out[nm] = 'refused: ' + str(e)[:100]",
    "print(json.dumps(out))"].join("\n")], { cwd: path.resolve(__dirname, "../../../installer") }).toString());
  ok("load.py: group due with a due column, and money alone, build", got["due and money"] === "built" && got["money alone"] === "built", got);
  ok("load.py: refuses as with another word, not a dict, a bad field, and group due with no due column",
     ["as a word not due or money", "as not a dict", "as a bad field name", "group due with no due column"].every((k) => /^refused/.test(got[k])), got);

  console.log(failed ? failed + " failed" : "viewdue all passed");
  process.exit(failed ? 1 : 0);
})();
