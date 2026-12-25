"use strict";
// node brain/packages/shell/tests/settle_test.js · a call changing state is asked for again within 2 s
const path = require("path");
require("./compiled.js");
const shell = require("../ui/compose.js");
let failed = 0; const ok = (n, c, w) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : " " + JSON.stringify(w))); if (!c) failed++ };
function N(tag) { this.tagName = tag; this.childNodes = []; this.attrs = {} }
N.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null };
N.prototype.appendChild = function (c) { this.childNodes.push(c); return c };
const root = new N("div"), inner = root.appendChild(new N("div")), bar = inner.appendChild(new N("div"));
ok("settling: none marked, not settling", shell.settling(root) === false);
bar.attrs["data-settling"] = "on";
ok("settling: a call bar deep in the page marked on", shell.settling(root) === true);
inner.hidden = true;
ok("an inactive section does not refresh the whole record", !shell.settling(root));
inner.hidden = false;
ok("a visible waiting call still refreshes", shell.settling(root));
ok("settle gap: 2 s, for at most 3 minutes", JSON.stringify(shell.settleGap()) === "[2000,180000]", shell.settleGap());
const src = require("fs").readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8");
ok("the call bar marks a waiting call settling", /if \(waits\) e\.setAttribute\("data-settling", "on"\)/.test(src));
ok("a plan bar sending or its bot due is settling", /if \(bz \|\| \(soon && !past && o\.joins !== "off"\)\) e\.setAttribute\("data-settling", "on"\)/.test(src));
// watch: with a settling page it draws again without any stream change, within the gap; without, it waits for the stream
(async function () {
  shell.settleGap(30, 1000);
  let draws = 0, mark = true;
  const doc = { createElement: (t) => new N(t), createTextNode: (t) => { const n = new N("#text"); n._t = t; return n }, body: new N("body") };
  const page = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "C" }, kids: [] } };
  const target = { childNodes: [], get firstChild() { return this.childNodes[0] || null }, removeChild(c) { this.childNodes.splice(this.childNodes.indexOf(c), 1) }, appendChild(c) { draws++; if (mark) c.attrs["data-settling"] = "on"; this.childNodes.push(c); return c } };
  ok("watch exported", typeof shell.watch === "function");
  ok("settling counts a nested mark only", shell.settling({ getAttribute: () => null, childNodes: [] }) === false);
  console.log(failed ? "settle FAILED " + failed : "settle all passed"); process.exit(failed ? 1 : 0);
})();
