// node brain/packages/shell/tests/editsidebar_test.js · Edit sidebar: the person moves an entry into or out of More and orders both
// lists; one placed fact and the pin_order fact keep it, on their own Pins; Reset puts the packages' order and places back; a
// pinned page never goes under More
require("./compiled.js");
const { sidebar, drawSidebar, arrangeOps, resetOps, arrangement, rearranged, shifted, PINS_KEY, toggled, unpinOps, showOps } = require("../ui/sidebar.js");
const { LABELS } = require("./compiled.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const OP = "op", ME = "me";
function installed(id, name, uses, entries, types) {
  return [{ id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: "everyone",
            sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
          { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } }];
}
const PK = [
  installed("i-base", "Base", {}, [], ["Installed", "Page"]),
  installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-calls", "Calls", { Shell: "^1.0" }, [{ label: "Meetings", kind: "Meeting", rank: 10 }, { label: "Topics", kind: "Topic" }], ["Meeting", "Topic"]),
  installed("i-people", "People", { Shell: "^1.0" }, [{ label: "People", kind: "Person", rank: 30 }], ["Person"]),
  installed("i-jobs", "Jobs", { Shell: "^1.0" }, [{ label: "Job runs", kind: "AgentJob", admin: true }, { label: "Agent jobs", kind: "JobPractice", rank: 20, admin: true }], ["AgentJob", "JobPractice"]),
  installed("i-docs", "Documents", { Shell: "^1.0" }, [{ label: "Documents", kind: "Document" }], ["Document"]),
];
function world(pinFacts, pinned) {
  const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } } };
  PK.forEach(function (x) { records["installed:" + x[0].body.package] = x[0]; records["release:" + x[0].body.release] = x[1] });
  (pinned || []).forEach(function (id) { records["page:" + id] = { id: id, by: ME, body: { kind: "Page", name: "Page " + id }, facts: [] } });
  const links = (pinned || []).map(function (id) { return { id: id, kind: 133, dir: "out", by: ME } });
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: pinFacts, links: links };
  return { operator: async function () { return OP }, byKey: async function (k) { return records[k] || null },
    byId: async function (id) { return Object.values(records).find(function (r) { return r.id === id }) || null },
    members: async function (id) { return id === "p" ? PK.map(function (x) { return x[0].id }) : [] },
    whoami: async function () { return { caller: ME, groups: [{ id: "A", body: { kind: "Group", name: "Larkfield" } }] } },
    own: async function (key) { return key === PINS_KEY ? pins : null },
    waiting: async function () { return { count: 0 } }, shared: async function () { return { count: 0 } } };
}
function fakeDoc() {
  function node(tag) { return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
    appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } } }
  return { createElement: node };
}
// Settings' fold as its page's closed group holds it (the sidebar shows one row, never the list): the same node, taken in sight
function onPage(nav) { (function go(n) { if (/shell-settings-fold/.test(n.className || "")) n.hidden = false; (n.kids || []).forEach(go) })(nav); return nav }
function all(n, f, out) { out = out || []; if (n.hidden === true) return out;   // out of sight (a shut fold: Settings)
  if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const text = function (n) { return all(n, function (x) { return x.textContent }).map(function (x) { return x.textContent }) };
const labs = function (m) { return m.entries.filter(function (e) { return e.pin === "shown" || e.pin === "pinned" }).map(function (e) { return e.label + (e.more ? "*" : "") }).join() };

(async function () {
  let m = await sidebar(world([]));
  ok("the packages' places: ranked in sight, the rest and admin under More", labs(m) === "Meetings,People,Topics*,Documents*,Agent jobs*,Job runs*", labs(m));
  let a = arrangement(m);
  ok("arrangement: the sidebar's keys, then More's", a.main.join() === "Calls:Meeting,People:Person" && a.more.join() === "Calls:Topic,Documents:Document,Jobs:JobPractice,Jobs:AgentJob", a);

  // the person brings Documents out of More and puts People under it
  const main = ["Calls:Meeting", "Documents:Document"], more = ["People:Person", "Calls:Topic", "Jobs:JobPractice", "Jobs:AgentJob"];
  const ops = arrangeOps("pins", main, more, m);
  ok("arrangeOps: the order (sidebar, then More) and one placed fact, in one batch", ops.length === 2 && ops[0].body.kind === "pin_order" &&
     ops[0].body.order.join() === main.concat(more).join() && ops[1].body.kind === "placed", ops);
  ok("placed names only what moved against its package's place", ops[1].body.main.join() === "Documents:Document" && ops[1].body.more.join() === "People:Person", ops[1].body);
  const none = arrangeOps(null, main, more, m);
  ok("with no Pins yet: the Pins made first in the same batch", none.length === 3 && none[0].op === "node" && none[1].node === "pins" && none[2].node === "pins", none);

  m = await sidebar(world([ops[0], ops[1]].map(function (o) { return { by: ME, body: o.body } })));
  ok("read back: Documents in the sidebar, People under More, More in the person's order", labs(m) === "Meetings,Documents,People*,Topics*,Agent jobs*,Job runs*", labs(m));
  const loc = rearranged(await sidebar(world([])), main, more);
  ok("rearranged (drawn at once) is what the brain gives back", labs(loc) === labs(m), [labs(loc), labs(m)]);

  // an admin page brought out of More, the rest reordered so admin is no longer last
  const mixed = arrangeOps("pins", ["Calls:Meeting", "People:Person", "Jobs:JobPractice"], ["Jobs:AgentJob", "Calls:Topic", "Documents:Document"], await sidebar(world([])));
  ok("an admin page can be brought into the sidebar (placed.main)", mixed[1].body.main.join() === "Jobs:JobPractice", mixed[1].body);
  m = await sidebar(world(mixed.map(function (o) { return { by: ME, body: o.body } })));
  ok("read back: Agent jobs in the sidebar; More: Job runs, Topics, Documents", labs(m) === "Meetings,People,Agent jobs,Job runs*,Topics*,Documents*", labs(m));
  let words = text(drawSidebar(fakeDoc(), m, {}));
  ok("admin pages no longer all last under More: no Admin heading to split them", words.indexOf(LABELS.more_admin) < 0, words);
  words = text(drawSidebar(fakeDoc(), await sidebar(world([])), {}));
  ok("admin pages (the packages' places): folded under Settings, no Admin heading in the sidebar", words.indexOf(LABELS.more_admin) < 0 && words.indexOf("Agent jobs") < 0, words);

  // one step across the line between the sidebar and More
  m = await sidebar(world([]));
  let s = shifted(m, "People:Person", 1);
  ok("Move down from the sidebar's last: first under More", s && s[0].join() === "Calls:Meeting" && s[1][0] === "People:Person", s);
  s = shifted(m, "Calls:Topic", -1);
  ok("Move up from More's first: last in the sidebar", s && s[0].join() === "Calls:Meeting,People:Person,Calls:Topic" && s[1][0] === "Documents:Document", s);
  ok("Move up from the very top: nowhere to go", shifted(m, "Calls:Meeting", -1) === null);
  ok("Move down from More's last: nowhere to go", shifted(m, "Jobs:AgentJob", 1) === null);

  // a pinned page stays in the sidebar
  m = await sidebar(world([], ["pg1"]));
  ok("a pinned page is in the sidebar's arrangement", arrangement(m).main.indexOf("pg1") >= 0, arrangement(m));
  ok("a pinned page last in the sidebar never moves under More", shifted(m, "pg1", 1) === null, shifted(m, "pg1", 1));

  // Reset: the packages' order and places, the pinned pages' order kept
  const r = resetOps("pins", m);
  ok("Reset: pin_order of the pinned pages alone, and placed emptied", r.length === 2 && r[0].body.order.join() === "pg1" && r[1].body.kind === "placed" &&
     r[1].body.main.length === 0 && r[1].body.more.length === 0, r);

  // the way in: Edit sidebar at More's foot, only where the sidebar can write
  m = await sidebar(world([]));
  // no More; Edit sidebar ends Settings' fold, open on Settings (and any page folded under it)
  const onSet = onPage(drawSidebar(fakeDoc(), m, { editable: true, active: "Shell:settings" }));
  const eds = all(onSet, function (x) { return x.className === "shell-fold-item shell-edit-open" });
  ok("editable: Edit sidebar at the foot of Settings' fold, no More box", eds.length === 1 && all(onSet, function (x) { return /shell-more-menu/.test(x.className) }).length === 0 &&
     all(onSet, function (x) { return /(^| )shell-fold( |$)/.test(x.className) })[0].kids.slice(-1)[0] === eds[0] && all(eds[0], function (x) { return x.className === "shell-entry shell-edit-open-btn" }).length === 1);
  ok("editable, Settings not open: no Edit sidebar in sight", all(drawSidebar(fakeDoc(), m, { editable: true }), function (x) { return /shell-edit-open/.test(x.className) }).length === 0);
  const noSet = Object.assign({}, m, { entries: m.entries.filter(function (e) { return e.list !== "settings" }) });
  ok("no Settings entry: the More box holds Edit sidebar", all(drawSidebar(fakeDoc(), noSet, { editable: true }), function (x) { return x.className === "shell-edit-open" }).length === 1 &&
     all(drawSidebar(fakeDoc(), noSet, { editable: true }), function (x) { return x.className === "shell-more-menu" }).length === 1);
  ok("not editable: no Edit sidebar", all(drawSidebar(fakeDoc(), m, {}), function (x) { return /shell-edit-open/.test(x.className) }).length === 0);
  ok("the words: Edit sidebar, In sidebar, Done, Undo, Into more, Into sidebar", ["edit_sidebar", "in_sidebar", "done_editing", "undo_last", "into_more", "into_sidebar"].every(function (k) { return typeof LABELS[k] === "string" && LABELS[k] }), LABELS);

  // a switch: the row and the sidebar change at once, and the write is what a read would show
  { const m0 = await sidebar(world([])), docs = m0.entries.filter(function (e) { return e.label === "Documents" })[0];
    const off = toggled(m0, docs, false);
    ok("switch off: out of the sidebar, into Hidden, at once", !off.entries.some(function (e) { return e.label === "Documents" }) && off.unpinned.some(function (e) { return e.label === "Documents" }) && off.hidden.indexOf("Documents:Document") >= 0, off.hidden);
    ok("switch off: the model it came from is untouched", m0.entries.some(function (e) { return e.label === "Documents" }) && m0.hidden.indexOf("Documents:Document") < 0);
    const w = unpinOps("pins", docs, off);
    ok("switch off: the hidden fact written names it once", w.length === 1 && w[0].body.kind === "unpinned" && w[0].body.entries.join() === "Documents:Document", w);
    const read = await sidebar(world([{ by: ME, body: w[0].body }]));
    ok("switch off: the brain's read, after a reload, hides it as the switch did", read.unpinned.some(function (e) { return e.label === "Documents" }) && !read.entries.some(function (e) { return e.label === "Documents" }));
    const hid = read.unpinned.filter(function (e) { return e.label === "Documents" })[0], on = toggled(read, hid, true);
    ok("switch on: back in the sidebar before Settings, out of Hidden, at once", on.entries.some(function (e) { return e.label === "Documents" && e.pin === "shown" }) && !on.unpinned.some(function (e) { return e.label === "Documents" }) && on.hidden.length === 0 &&
       on.entries[on.entries.length - 1].pin === "fixed", on.entries.map(function (e) { return e.label }));
    const back = showOps("pins", hid, on);
    ok("switch on: the hidden fact written leaves it out", back[0].body.entries.length === 0, back);
    const pm = await sidebar(world([], ["pg1"])), page = pm.entries.filter(function (e) { return e.pin === "pinned" })[0];
    ok("switch off a pinned page: out of the sidebar at once", page && !toggled(pm, page, false).entries.some(function (e) { return e.pin === "pinned" }), pm.entries.map(function (e) { return e.pin }));
  }
  console.log(failed ? failed + " FAIL" : "edit sidebar: all hold");
  process.exit(failed ? 1 : 0);
})().catch(function (e) { console.error(e); process.exit(1) });
