/* node brain/packages/shell/tests/homebox_test.js · the boxes packages add to the home (host.js homeBoxesOf): only a home
 *   contribution on page:home that fits the catalog's homebox part, whose package is in the viewer's reach; at most six, each key
 *   once, by rank, then layer, package and key; a title is plain text. Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } };
const host = require("../ui/host.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const box = (key, more, part) => Object.assign({ slot: "home", on: "page:home", package: "Desk", layer: 3, release: "Desk@1.0.0", _key: "contribution:desk/" + key,
  part: Object.assign({ key: key, kind: "Deal", title: "Box " + key }, part || {}) }, more || {});
const keys = (list) => list.map((b) => b.key).join(",");

ok("one that fits, in reach: drawn with its package", keys(host.homeBoxesOf([box("a")], ["Desk"])) === "a" && host.homeBoxesOf([box("a")], ["Desk"])[0].package === "Desk");
ok("no reach read: none is drawn", host.homeBoxesOf([box("a")], null).length === 0);
ok("its package out of the viewer's reach: not drawn", host.homeBoxesOf([box("a")], ["Other"]).length === 0);
ok("another slot or another page: not a home box", host.homeBoxesOf([box("a", { slot: "section" }), box("b", { on: "type:Deal" })], ["Desk"]).length === 0);
ok("a part the catalog refuses: not drawn (rows past five, a key it does not know, a link)",
   host.homeBoxesOf([box("a", null, { rows: { lim: 9 } }), box("b", null, { href: "/x" }), box("c", null, { title: "<img src=x onerror=alert(1)>" })], ["Desk"]).length === 0);
const six = ["f", "e", "d", "c", "b", "a", "g"].map((k, i) => box(k, null, { rank: i }));
ok("at most six, lowest rank first", keys(host.homeBoxesOf(six, ["Desk"])) === "f,e,d,c,b,a");
ok("each key once: the first in order keeps it",
   keys(host.homeBoxesOf([box("a", { package: "Zed", release: "Zed@1.0.0" }, { title: "Second" }), box("a", null, { title: "First" })], ["Desk", "Zed"])) === "a"
   && host.homeBoxesOf([box("a", { package: "Zed" }, { title: "Second" }), box("a", null, { title: "First" })], ["Desk", "Zed"])[0].part.title === "First");
ok("same rank: lower layer first, then package",
   keys(host.homeBoxesOf([box("x", { layer: 4 }), box("y", { layer: 2, package: "Zed" }), box("z", { layer: 2 })], ["Desk", "Zed"])) === "z,y,x");
ok("a title is plain text, cut to the Shell's length",
   host.homeBoxesOf([box("a", null, { title: "Open\u0000deals" })], ["Desk"])[0].part.title === "Open deals");

console.log(failed ? failed + " failed" : "all passed");
process.exit(failed ? 1 : 0);
