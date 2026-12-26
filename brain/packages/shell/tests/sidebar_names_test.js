// node brain/packages/shell/tests/sidebar_names_test.js · the Shell is layer 1: ui/sidebar.js names no package above it and no
// Type of one; an entry says where it folds (its Entry's under = "<primitive>"); the Shell reads that word and nothing else
const fs = require("fs"), path = require("path");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const root = path.join(__dirname, "../..");
const names = new Set();
fs.readdirSync(root).forEach(function (d) {
  const f = path.join(root, d, "package.py"); if (/^(\d_)?(base|shell)$/.test(d) || !fs.existsSync(f)) return;   // layer 0 (Base) is below the Shell
  const mods = path.join(root, d, "models");   // its Types: in models/, or in package.py itself
  const src = [f].concat(fs.existsSync(mods) ? fs.readdirSync(mods).filter((x) => x.endsWith(".py")).map((x) => path.join(mods, x)) : []).map((x) => fs.readFileSync(x, "utf8")).join("\n");
  const m = /Package\(\s*(?:name\s*=\s*)?"([^"]+)"/.exec(src); if (m) names.add(m[1]);
  const re = /^class (\w+)\((?:Node|Named)\)/mg; let t; while ((t = re.exec(src))) names.add(t[1]);
});
ok("the scan found the packages above the Shell and their Types", names.size > 20 && names.has("Wiki") && names.has("Person"), [...names]);
// the code alone: comments out, then every string literal and every object key
const code = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'\\])\/\/.*$/mg, "$1");
const hits = [];
const lit = /"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'/g; let s;
while ((s = lit.exec(code))) { const v = s[1] != null ? s[1] : s[2]; v.split(/[^A-Za-z0-9_]+/).forEach(function (w) { if (names.has(w)) hits.push(w + " in " + JSON.stringify(v)) }) }
const key = /[{,]\s*([A-Z][A-Za-z0-9_]*)\s*:/g; let k;
while ((k = key.exec(code))) if (names.has(k[1])) hits.push(k[1] + " as a key");
ok("sidebar.js names no package or Type above the Shell", hits.length === 0, hits);
ok("no fold table: foldOf reads the entry's under", !/\bFOLD\s*=\s*\{/.test(code) && /entry\.under/.test(code));
console.log(fails ? fails + " failed" : "sidebar names all passed"); process.exitCode = fails ? 1 : 0;
