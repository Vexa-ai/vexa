// node brain/packages/shell/tests/pagesfit_test.js · every page of the packages beside the Shell fits its contract. One that doesn't draws
// nothing (compose.draw gives no element): the record page then shows its fields with a line saying why (host.js unfitOf), never an
// empty panel.
const path = require("path"), fs = require("fs");
const { execFileSync } = require("child_process");
require("./compiled.js");
const compose = require("../ui/compose.js");
const OPEN = path.resolve(__dirname, "../../../installer");
const out = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, os, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "d = from_disk(PACKAGES, SAMPLES); comps = {}; contract = None",
  "for n in sorted(os.listdir(PACKAGES)):",
  "    if not os.path.isdir(os.path.join(PACKAGES, n)): continue",
  "    s = n.split('_', 1)[-1]",
  "    try: p = compile_package(d, s)",
  "    except Exception: continue",
  "    if s == 'shell': contract = json.loads(p['contracts/composition.v1/components.json'])",
  "    for k, v in p.items():",
  "        if not k.endswith('.json'): continue",
  "        try: t = json.loads(v)",
  "        except Exception: continue",
  "        if isinstance(t, dict) and isinstance(t.get('composition'), dict): comps[s + ':' + str(t.get('name', k))] = t['composition']",
  "print(json.dumps({'contract': contract, 'comps': comps}))"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
let fails = 0;
const ok = (name, cond, extra) => { console.log((cond ? "ok  " : "FAIL") + " " + name + (cond || extra === undefined ? "" : " " + JSON.stringify(extra))); if (!cond) fails++ };
const names = Object.keys(out.comps);
ok("the packages have pages to check", names.length > 10, names.length);
names.forEach((n) => { const r = compose.check(out.comps[n], out.contract); ok(n + " fits the contract", r.length === 0, r.slice(0, 3)) });
// a page that does not fit: the record page's stand-in has the fields and the line, and itself fits
const bad = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "x", meta: "a string" }, kids: [] } };
ok("a string meta is refused", compose.check(bad, out.contract).length === 1);
const src = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8");
ok("the record page stands in its fields for an unfit page", /var unfit = type && type\.composition \? unfitOf\(comp0, contract\)/.test(src) && /fieldsPage\(type, body, title, \(shellWords\(\)\.SENTENCES \|\| \{\}\)\.page_unfit\)/.test(src));
const stand = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "x", meta: [{ value: "why" }] }, kids: [{ c: "kv", p: { rows: [{ label: "Stage", value: "trial" }] } }] } };
ok("that stand-in fits the contract", compose.check(stand, out.contract).length === 0, compose.check(stand, out.contract));
console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
