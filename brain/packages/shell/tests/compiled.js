/* the Shell's words and icons as the compiler writes them (contracts/words.json, contracts/icons.json), for the tests: never a
   copy, always compiled from package.py now */
const path = require("path");
const { execFileSync } = require("child_process");
const OPEN = path.resolve(__dirname, "../../../installer");
const out = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "p = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')",
  "print(json.dumps({'words': json.loads(p['contracts/words.json']), 'icons': json.loads(p['contracts/icons.json']), 'css': p['ui/colors.css'].decode(), 'colors': json.loads(p['contracts/colors.json'])}))"].join("\n")], { cwd: OPEN }));
require("../ui/words.js").setWords(out.words, out.icons);
module.exports = { COLORS: out.colors, COLORS_CSS: out.css, WORDS: out.words, ICONS: out.icons, LABELS: out.words.labels, MISSING: out.words.missing, ARROWS: out.words.arrows, TIMES: out.words.times };
