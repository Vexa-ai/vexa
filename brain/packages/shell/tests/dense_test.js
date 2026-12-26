/* node brain/packages/shell/tests/dense_test.js · Thread dense: a turn's first sentence is its headline, the rest its gist; a
 * [[link]]'s words never split; the style sheet draws a dense list as rows. */
const fs = require("fs"), path = require("path");
require("./compiled.js");
const { headGist } = require("../ui/compose.js");
let failed = 0;
const ok = (name, cond, got) => { if (cond) console.log("ok   " + name); else { failed++; console.log("FAIL " + name + " " + JSON.stringify(got)) } };

let hg = headGist("The example team is planning a longer trial of the weekly notes. It starts with two groups, on Monday and on Friday.");
ok("dense: the first sentence is the headline", hg[0] === "The example team is planning a longer trial of the weekly notes.", hg);
ok("dense: the rest is the gist", hg[1] === "It starts with two groups, on Monday and on Friday.", hg);
hg = headGist("Twenty years at [[Example Ltd. UK|0b0b0b0b-0000-0000-0000-000000000000]] in design. Then Larkfield.");
ok("dense: a link's own full stop never ends the sentence", hg[0].indexOf("]]") > 0 && hg[1] === "Then Larkfield.", hg);
hg = headGist("One line only");
ok("dense: a turn of one sentence has no gist", hg[0] === "One line only" && hg[1] === "", hg);
hg = headGist("Yes. That is right, we can do it.");
ok("dense: a very short first sentence stays with the next", hg[1] === "", hg);
ok("dense: nothing is no words", headGist(null)[0] === "" && headGist(null)[1] === "", headGist(null));

const css = fs.readFileSync(path.join(__dirname, "..", "ui", "shell.css"), "utf8");
ok("dense: the style sheet draws the dense list as rows (second, initials, words)", /\.shell-xturns-dense > li\.shell-xturn \{[^}]*grid-template-columns: 44px 24px/.test(css));
const src = fs.readFileSync(path.join(__dirname, "..", "ui", "compose.js"), "utf8");
ok("dense: the thread takes dense on", /p\.dense === "on" \? "shell-xturns shell-xturns-dense"/.test(src));
if (failed) { console.log(failed + " failed"); process.exit(1) }
console.log("all passed");
