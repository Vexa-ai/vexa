// node brain/packages/shell/tests/lastmet_test.js · a linked column with its own words: no value always says why and the fix, from what
// the read found; read whole with nothing linked, never, naming what was searched; met, the newest one's time and its record to
// open. The words are the page's package's; the Shell holds none of them.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");
const path = require("path"), fs = require("fs");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const SAYS = { never: "N searched {searched}", off: "OFF fix", cut: "CUT", hidden: "HID", unread: "UNR", unknown: "UNK" };
const D = { link: 105, dir: "out", kind: "Meeting", newest: "started_at", where: { status: ["completed"] }, count: "meetings", opens: "last_met_call",
            searched: [{ name: "calls" }, { name: "calendar", provider: "calendar" }], says: SAYS };
const spec = host.linkedSpec({ linked: { last_met: D } }), CANT = "Can't check";
const mt = (id, at, status) => ({ id, body: JSON.stringify({ kind: "Meeting", started_at: at, status }) });
const link = (node, more) => Object.assign({ kind: 105, dir: "out", node }, more || {});
const P = (id, links, more) => Object.assign({ id, links }, more || {});
const ans = { nodes: [
  P("met", [link(mt("m1", "2026-12-01T10:00:00Z", "completed")), link(mt("m2", "2026-12-09T10:00:00Z", "completed")), link(mt("m3", "2026-12-20T10:00:00Z", "scheduled"))]),
  P("none", []),
  P("cut", [link(mt("m4", "2026-12-02T10:00:00Z", "completed"))], { links_next: "x" }),
  P("hid", [link(null)]),
  P("big", [link(mt("m5", "2026-12-03T10:00:00Z", "completed")), link(null, { node_too_large: true })]),
], unread: [{ id: "unr" }] };
const IDS = ["met", "none", "cut", "hid", "big", "unr", "gone"];
const on = [{ provider: "google-calendar", status: "active" }], offCal = [{ provider: "google-calendar", status: "revoked" }];

ok("the spec with opens, searched and says is read", !!spec && spec.last_met.opens === "last_met_call", spec);
let v = host.linkedValues(spec, ans, IDS, CANT, { any: true, conns: on });
ok("met: the newest completed call's time, its id to open, how many", v.met.last_met === "2026-12-09T10:00:00Z" && v.met.last_met_call === "m2" && v.met.meetings === 2, v.met);
ok("read whole, nothing linked, calls readable and a calendar on: never, naming calls and calendar", v.none.last_met === "N searched calls and calendar" && v.none.meetings === 0, v.none);
ok("a read cut short: the cut words, never “never”", v.cut.last_met === "CUT" && v.cut.meetings === "CUT", v.cut);
ok("a linked record not given: the hidden words", v.hid.last_met === "HID", v.hid);
ok("a linked record too large to give: the hidden words, even beside one it read", v.big.last_met === "HID" && v.big.last_met_call === undefined, v.big);
ok("a row the core did not read, or left out of the answer: the unread words", v.unr.last_met === "UNR" && v.gone.last_met === "UNR", [v.unr, v.gone]);
v = host.linkedValues(spec, ans, ["none"], CANT, { any: true, conns: offCal });
ok("the calendar revoked: never names calls alone", v.none.last_met === "N searched calls", v.none);
v = host.linkedValues(spec, ans, ["none"], CANT, { any: true, conns: null });
ok("connections not known: never names only what needs no connection", v.none.last_met === "N searched calls", v.none);
v = host.linkedValues(spec, ans, ["none", "met"], CANT, { any: false, conns: on });
ok("no call of theirs readable at all: not connected, with the fix; a met row is still met", v.none.last_met === "OFF fix" && v.met.last_met_call === "m2", v);
v = host.linkedValues(spec, ans, ["none"], CANT, { any: null, conns: on });
ok("whether any call is readable not known: the unknown words, never a guess", v.none.last_met === "UNK", v.none);
v = host.linkedValues(spec, null, ["met"], CANT, { any: true, conns: on });
ok("the read itself failed: the unread words", v.met.last_met === "UNR", v.met);
const bare = host.linkedSpec({ linked: { last_met: Object.assign({}, D, { says: undefined, searched: undefined, opens: undefined }) } });
v = host.linkedValues(bare, ans, ["none", "cut"], CANT, null);
ok("a column with no words of its own: Can't check, as before", v.none.last_met === CANT && v.cut.last_met === CANT, v);
ok("says with an unknown state, or searched with no name, is no spec",
   host.linkedSpec({ linked: { last_met: Object.assign({}, D, { says: { later: "x" } }) } }) === null
   && host.linkedSpec({ linked: { last_met: Object.assign({}, D, { searched: [{ provider: "calendar" }] }) } }) === null);
const src = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8").replace(/(^|\s)\/\/ .*$/gm, "$1");   // its code, without comments
ok("the Shell holds none of the page's words", ["Never met", "aren’t connected", "Vexa meetings", "too many calls"].every(function (w) { return src.indexOf(w) < 0 }));
console.log(failed ? failed + " failed" : "lastmet all passed");
process.exit(failed ? 1 : 0);
