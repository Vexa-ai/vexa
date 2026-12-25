/* node brain/packages/shell/tests/foldlink_test.js · (1) a folding section keeps the person's last press for the page however the page
 * is drawn again, and fold open starts open; (2) a [[...]] that is no [[Name|<id>]] shows its words, never its brackets. */
const fs = require("fs"), path = require("path");
require("./compiled.js");
const { wikiPlain, mdInline, foldMemory } = require("../ui/compose.js");
let failed = 0;
const ok = (name, cond, got) => { if (cond) console.log("ok   " + name); else { failed++; console.log("FAIL " + name + " " + JSON.stringify(got)) } };
const ID = "0b000000-0000-8000-8000-000000000001";

ok("link: an empty alias is the name", wikiPlain("met [[Ana Example|]] today") === "met Ana Example today", wikiPlain("met [[Ana Example|]] today"));
ok("link: a blank alias is the name", wikiPlain("met [[Ana Example|   ]] today") === "met Ana Example today", wikiPlain("met [[Ana Example|   ]] today"));
ok("link: a name and its id stays a link", wikiPlain("[[Ben Example|" + ID + "]]") === "[[Ben Example|" + ID + "]]");
ok("link: id first is turned round", wikiPlain("[[" + ID + "|Ben Example]]") === "[[Ben Example|" + ID + "]]", wikiPlain("[[" + ID + "|Ben Example]]"));
ok("link: a page and its words is its words", wikiPlain("[[Ben Example|Ben]] said") === "Ben said", wikiPlain("[[Ben Example|Ben]] said"));
ok("link: a bare page is its name", wikiPlain("[[ExampleCorp]] grew") === "ExampleCorp grew");
ok("link: empty brackets are nothing", wikiPlain("a [[]] b") === "a  b", wikiPlain("a [[]] b"));
ok("link: a lone [[ or ]] goes", wikiPlain("a [[ b ]] c [[d") === "a  b  c d" || !/\[\[|\]\]/.test(wikiPlain("a [[ b ]] c [[d")), wikiPlain("a [[ b ]] c [[d"));
const words = (runs) => runs.map((r) => r.v).join("");
let r = mdInline("met [[Ana Example|]] today");
ok("md: an empty alias falls back to the name", !/\[\[|\]\]/.test(words(r)) && words(r).indexOf("Ana Example") >= 0, r);
r = mdInline("met [[Ana Example|  ]] today");
ok("md: a blank alias falls back to the name", !/\[\[|\]\]/.test(words(r)) && words(r).indexOf("Ana Example") >= 0, r);
r = mdInline("[[Ben Example|Ben]] said");
ok("md: a page and its words with no id is its words", words(r) === "Ben said", r);
r = mdInline("a [[ broken");
ok("md: a lone [[ never shows", !/\[\[/.test(words(r)), r);
r = mdInline("[[Ben Example|" + ID + "]]");
ok("md: a name and its id stays a link", r.length === 1 && r[0].t === "wl" && r[0].id === ID, r);

const src = fs.readFileSync(path.join(__dirname, "..", "ui", "compose.js"), "utf8");
ok("fold: the memory is the module's, not the drawing's", typeof foldMemory === "function" && typeof foldMemory() === "object");
ok("fold: a press writes the memory", /FOLD_MEMORY\[fk\] = on \? "open" : "folded"/.test(src));
ok("fold: a drawing reads the memory before its start", /fm = FOLD_MEMORY\[fk\], fo = fm \? fm === "open" : p\.fold === "open"/.test(src));
ok("fold: open starts unfolded", /if \(!fo\) e\.className \+= " shell-folded"/.test(src));
ok("fold: the page and stable section key precede the title fallback",
   src.includes('var fk = String(subject || "") + "|" + String(val(p.id) || val(p.title))'));
if (failed) { console.log(failed + " failed"); process.exit(1) }
console.log("all passed");
