/* node brain/packages/shell/tests/nothinghere_test.js · a page that is not here, and a person's initials:
 *   “Nothing here” shows only its way home (“Go to Meetings →”), never a heading over an empty block;
 *   a person's initials are readable on the person tint in dark (the tint's own text colour, never --on-avatar). Test data only. */
require("./compiled.js");
const fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const host = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8");
const comp = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8");
const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");

const ways = host.match(/c: "section", p: \{ [^}]*more: Lw\.go_to \+ " " \+ e0\.label[^}]*\}/g) || [];
ok("both Nothing here pages (a lost link, an unknown list) draw their way home", ways.length === 2, ways.length);
ok("... as a plain section with no heading (title \"\"), never the list's name over an empty block",
   ways.every((w) => /look: "plain", title: ""/.test(w) && !/title: e0\.label/.test(w)), ways);
ok("compose draws a section titled \"\" as an empty heading (no missing mark), its link in it",
   /val\(p\.title\) === "" \? e\.appendChild\(el\("h2", "shell-title shell-title-none"\)\)/.test(comp), null);
ok("that link stands where the heading would be (not floated right)",
   /\.shell-section-plain > \.shell-title-none > \.shell-section-more \{ float: none; \}/.test(css), null);
ok("a person's initials wear the tint's text colour",
   /\.shell-av\.shell-av-named \{ background: var\(--info-tint\); color: var\(--info-text\); \}/.test(css), null);
ok("the tint and its text are the same family the Shell already pairs (chips, cites: info-tint with info-text; colors.css gives both, dark #8dbbff on #6ea8fe24)", /background: var\(--info-tint\); color: var\(--info-text\)/.test(css.replace(/\.shell-av\.shell-av-named[^\n]*/, "")), null);

const shell = require("../ui/compose.js");
const { contract } = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(json.dumps({'contract': json.loads(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'])}))"].join("\n")],
  { cwd: path.resolve(__dirname, "../../../installer") }));
const pg = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Nothing here", lede: "x" },
  kids: [{ c: "section", p: { look: "plain", title: "", more: "Go to Meetings", more_href: "/?t=Meeting" }, kids: [] }] } };
ok("compose's check takes the Nothing here page", shell.check(pg, contract).length === 0, shell.check(pg, contract));
console.log(failed ? failed + " failed" : "nothinghere all passed");
process.exit(failed ? 1 : 0);
