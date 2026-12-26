// node brain/packages/shell/tests/stagelabel_test.js · a list's stage tabs say the view's own words for its stages (Email:
// “Not written”, not “Unwritten”), as its State column does; a stage the view names no word for keeps its own name.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const V = { labels: { stage: { unwritten: "Not written", drafted: "Waiting for you", filed: "In Files" } } };
ok("a stage the view names reads the view's word", host.stageLabel(V, "stage", "unwritten") === "Not written" && host.stageLabel(V, "stage", "filed") === "In Files", host.stageLabel(V, "stage", "unwritten"));
ok("a stage it does not name keeps its own name", host.stageLabel(V, "stage", "held") === host.stageLabel(null, "stage", "held") && /held/i.test(host.stageLabel(V, "stage", "held")), host.stageLabel(V, "stage", "held"));
ok("labels for another field, or none, change nothing", host.stageLabel({ labels: { state: { unwritten: "X" } } }, "stage", "unwritten") === host.stageLabel(null, "stage", "unwritten"));
console.log(failed ? failed + " failed" : "stagelabel all passed");
process.exit(failed ? 1 : 0);
