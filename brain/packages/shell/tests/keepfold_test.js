/* node brain/packages/shell/tests/keepfold_test.js · a live page drawn again keeps what the person chose: a folding section opened by a
 * press stays open on the next drawing, found by its title and its place among sections of the same title; one never pressed keeps
 * the page's own default */
require("./compiled.js");
const { choices, keepChoices } = require("../ui/compose.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++ }

function T(v) { this.nodeType = 3; this.nodeValue = v }
function E(cls) { this.className = cls; this.childNodes = []; this.attrs = {} }
E.prototype.appendChild = function (c) { this.childNodes.push(c); return c };
Object.defineProperty(E.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
E.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v) };
E.prototype.getAttribute = function (k) { return k in this.attrs ? this.attrs[k] : null };
E.prototype.querySelectorAll = function (sel) {
  const want = sel.replace(/^\./, ""), out = [];
  (function w(n) { (n.childNodes || []).forEach(function (c) { if (c instanceof E) { if (c.className.split(" ").indexOf(want) >= 0) out.push(c); w(c) } }) })(this);
  return out;
};
function page(foldedA, foldedB) {
  const root = new E("shell-frame");
  [["What they told each other", foldedA], ["Notes", foldedB], ["What they told each other", true]].forEach(function (x) {
    const s = root.appendChild(new E("shell-section" + (x[1] ? " shell-folded" : ""))), h = s.appendChild(new E("shell-title"));
    h.appendChild(new T(x[0])); h.setAttribute("role", "button"); h.setAttribute("aria-expanded", x[1] ? "false" : "true");
  });
  return root;
}
// the person opens the first “What they told each other”; the next drawing folds every folding section again
const before = page(true, true), s0 = before.childNodes[0];
s0.className = "shell-section"; s0.setAttribute("data-chose", "open");
const kept = choices(before);
ok("the choice is read by title and place", JSON.stringify(kept) === JSON.stringify({ "What they told each other#1": "open" }), kept);
const after = page(true, true);
keepChoices(after, kept);
ok("the opened section stays open", !/shell-folded/.test(after.childNodes[0].className), after.childNodes[0].className);
ok("its heading says so", after.childNodes[0].firstChild.getAttribute("aria-expanded") === "true");
ok("a section never pressed keeps the page's default", /shell-folded/.test(after.childNodes[1].className) && /shell-folded/.test(after.childNodes[2].className));
// folded by a press stays folded where the page would draw it open
const b2 = page(false, false); b2.childNodes[1].className += " shell-folded"; b2.childNodes[1].setAttribute("data-chose", "folded");
const a2 = page(false, false); keepChoices(a2, choices(b2));
ok("a section folded by a press stays folded", /shell-folded/.test(a2.childNodes[1].className) && !/shell-folded/.test(a2.childNodes[0].className));
s0.id = "shell-s-brief";
const renamed = page(true, true);
renamed.childNodes[1].id = s0.id;
keepChoices(renamed, choices(before));
ok("a keyed choice follows its renamed section only",
   /shell-folded/.test(renamed.childNodes[0].className) && !/shell-folded/.test(renamed.childNodes[1].className));
ok("no DOM to read: nothing kept, nothing thrown", JSON.stringify(choices(null)) === "{}");
process.exit(failed ? 1 : 0);
