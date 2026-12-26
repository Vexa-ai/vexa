// node brain/packages/shell/tests/keptname_test.js · a pinned page whose record has no name or title of its own (a Meeting, titled by
// its calendar event) says its title as last shown on this device, never “—”
require("./compiled.js");
const { drawSidebar } = require("../ui/sidebar.js");
const { MISSING } = require("./compiled.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
function fakeDoc(kept) {
  const store = { v: kept ? JSON.stringify(kept) : null, getItem: function () { return this.v }, setItem: function (k, v) { this.v = v } };
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node, defaultView: { localStorage: store } };
}
function all(n, f, out) { out = out || []; if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const label = (nav) => all(nav, (x) => x.className === "shell-entry-text").map((x) => x.textContent);
const M = (lab) => ({ entries: [{ label: "Meetings", pin: "shown", kind: "Meeting", icon: "meeting" },
                                { label: lab, pin: "pinned", id: "m-1", kind: "Meeting", icon: "meeting" }], pins: {} });
let nav = drawSidebar(fakeDoc({ "m-1": "Example weekly meeting" }), M(null), {});
ok("a pinned page with no name says its title as last shown", label(nav).indexOf("Example weekly meeting") >= 0, label(nav));
nav = drawSidebar(fakeDoc({ "m-1": "Old title" }), M("Its own name"), {});
ok("its own name wins over a kept title", label(nav).indexOf("Its own name") >= 0 && label(nav).indexOf("Old title") < 0, label(nav));
nav = drawSidebar(fakeDoc(null), M(null), {});
ok("never shown here: the missing mark, as before", label(nav).indexOf(MISSING) >= 0, label(nav));
console.log(failed ? failed + " failed" : "kept name all passed"); process.exit(failed ? 1 : 0);
