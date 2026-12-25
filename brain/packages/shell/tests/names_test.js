/* node brain/packages/shell/tests/names_test.js · no ui file declares one function name twice in one scope: the later one silently
 * replaces the earlier (a press then opens another thing). Scope is read off the
 * indent, which every ui file keeps to two spaces a level; one between the two that is less deep ends it. */
const fs = require("fs"), path = require("path"), UI = path.resolve(__dirname, "../ui");
let failed = 0;
fs.readdirSync(UI).filter((f) => f.endsWith(".js")).forEach((f) => {
  const open = [];   // per indent: the names declared in the scope still open there
  fs.readFileSync(path.join(UI, f), "utf8").split("\n").forEach((l, n) => {
    if (!l.trim()) return;
    const at = l.match(/^ */)[0].length; open.length = Math.min(open.length, at + 1);
    const m = l.match(/^ *function (\w+)\(/); if (!m) return;
    const seen = open[at] = open[at] || {};
    if (seen[m[1]]) { failed++; console.log("FAIL " + f + ": " + m[1] + " at lines " + seen[m[1]] + " and " + (n + 1)) }
    seen[m[1]] = n + 1;
  });
});
if (failed) process.exit(1);
console.log("ok   every function has its own name");
