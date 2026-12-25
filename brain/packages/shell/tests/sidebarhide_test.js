// node brain/packages/shell/tests/sidebarhide_test.js · the sidebar's More: agent and admin pages (an Entry's admin = True) always under More, after the person's work, in a group of
// their own; hidden entries listed under More as Hidden (n), each with Show; every shown entry, More's too, can be hidden
require("./compiled.js");
const { sidebar, drawSidebar, unpinOps, showOps, PINS_KEY } = require("../ui/sidebar.js");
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
  installed("i-base", "Base", {}, [], ["Installed"]),
  installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-calls", "Calls", { Shell: "^1.0" }, [{ label: "Meetings", kind: "Meeting", rank: 10 }, { label: "Topics", kind: "Topic" }], ["Meeting", "Topic"]),
  installed("i-people", "People", { Shell: "^1.0" }, [{ label: "People", kind: "Person", rank: 30 }], ["Person"]),
  installed("i-jobs", "Jobs", { Shell: "^1.0" }, [{ label: "Job runs", kind: "AgentJob", admin: true }, { label: "Agent jobs", kind: "JobPractice", rank: 20, admin: true }], ["AgentJob", "JobPractice"]),
  installed("i-docs", "Documents", { Shell: "^1.0" }, [{ label: "Documents", kind: "Document", under: "spaces" }], ["Document"]),
];
function world(pinFacts) {
  const records = { "collection:packages": { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } } };
  PK.forEach(function (x) { records["installed:" + x[0].body.package] = x[0]; records["release:" + x[0].body.release] = x[1] });
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: pinFacts, links: [] };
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
function all(n, f, out) { out = out || []; if (n.hidden === true) return out;   // out of sight (a shut fold, such as Settings)
  if (f(n)) out.push(n); (n.kids || []).forEach(function (k) { all(k, f, out) }); return out }
const text = function (n) { return all(n, function (x) { return x.textContent }).map(function (x) { return x.textContent }) };

(async function () {
  let m = await sidebar(world([]));
  const shown = m.entries.filter(function (e) { return e.pin === "shown" });
  const lab = shown.map(function (e) { return e.label + (e.more ? "*" : "") });
  ok("in sight: the ranked pages, never an admin one even when ranked", lab.slice(0, 2).join() === "Meetings,People", lab);
  ok("under More: the person's work first, the agent and admin pages after", lab.slice(2).join() === "Topics*,Documents*,Agent jobs*,Job runs*", lab);
  let nav = drawSidebar(fakeDoc(), m, {});
  const words = text(nav);
  // no More of package entries; every entry folds under a primitive or Settings
  ok("admin pages fold under Settings, out of sight until Settings is current", words.indexOf("Agent jobs") < 0 &&
     text(onPage(drawSidebar(fakeDoc(), m, { active: "Shell:settings" }))).indexOf("Agent jobs") > text(onPage(drawSidebar(fakeDoc(), m, { active: "Shell:settings" }))).indexOf("Settings") &&
     text(drawSidebar(fakeDoc(), m, { active: "Jobs:JobPractice" })).indexOf("Agent jobs") < 0, words);
  ok("Documents (its Entry says under = spaces) fold under Spaces, carried from Installed: Spaces is current on the Documents page", all(drawSidebar(fakeDoc(), m, { active: "Documents:Document" }), function (x) { return x.attrs && x.attrs["data-prim"] === "spaces" && x.attrs["aria-current"] === "page" }).length === 1);
  ok("nothing hidden: no Hidden", words.indexOf(LABELS.hidden_entries) < 0);
  // Settings' fold in an order a person can scan: their pages A to Z, then the agent and
  // admin pages under a small heading, A to Z; and no scroll box of its own inside the sidebar
  { const sn = onPage(drawSidebar(fakeDoc(), m, { active: "Shell:settings" })), sf = all(sn, function (x) { return /shell-settings-fold/.test(x.className) })[0];
    const fw = sf.kids.map(function (k) { return k.className === "shell-fold-head" ? "#" + k.textContent : text(k)[0] });
    const head = fw.indexOf("#" + LABELS.more_admin), own = fw.slice(0, head), adm = fw.slice(head + 1);
    ok("Settings' fold: the person's pages A to Z, then “" + LABELS.more_admin + "”, its pages A to Z", head > 0 && adm.join() === "Agent jobs,Job runs"
       && own.join() === own.slice().sort(function (a, b) { return a.localeCompare(b) }).join(), fw);
    const css = require("fs").readFileSync(require("path").join(__dirname, "../ui/shell.css"), "utf8");
    ok("the fold never scrolls on its own: only the sidebar does", /\.shell-settings-fold \{ max-height: none; overflow: visible; \}/.test(css) && !/\.shell-settings-fold \{[^}]*overflow-y: auto/.test(css), null); }

  const docs = shown.filter(function (e) { return e.label === "Documents" })[0];
  const hide = unpinOps("pins", docs, m);
  ok("Hide: one unpinned fact naming it", hide.length === 1 && hide[0].body.kind === "unpinned" && hide[0].body.entries.join() === "Documents:Document", hide);

  m = await sidebar(world([{ by: ME, body: { kind: "unpinned", entries: ["Documents:Document", "People:Person"] } }]));
  ok("hidden ones leave the list", !m.entries.some(function (e) { return e.label === "Documents" || e.label === "People" }));
  nav = onPage(drawSidebar(fakeDoc(), m, { active: "Shell:settings" }));
  const w2 = text(nav), hid = all(nav, function (x) { return x.attrs && x.attrs["data-show"] });
  ok("Hidden (n) at the foot of Settings' fold, after the pages folded there", w2.indexOf(LABELS.hidden_entries) > w2.indexOf("Job runs") && w2.indexOf("Job runs") > w2.indexOf("Settings") &&
     w2[w2.indexOf(LABELS.hidden_entries) + 1] === "2" && all(nav, function (x) { return x.className === "shell-fold-item shell-hidden-menu" }).length === 1 &&
     all(nav, function (x) { return /shell-more-menu/.test(x.className) }).length === 0, w2);
  ok("Settings not open: Hidden out of sight", text(drawSidebar(fakeDoc(), m, {})).indexOf(LABELS.hidden_entries) < 0);
  ok("each hidden entry listed with Show", hid.map(function (x) { return x.attrs["data-show"] }).sort().join() === "Documents:Document,People:Person"
     && hid.every(function (x) { return text(x).indexOf(LABELS.show_entry) >= 0 }), hid.map(text));
  const back = showOps("pins", m.unpinned.filter(function (e) { return e.label === "People" })[0], m);
  ok("Show: the hidden list again, without it", back[0].body.kind === "unpinned" && back[0].body.entries.join() === "Documents:Document", back);

  m = await sidebar(world([{ by: ME, body: { kind: "unpinned", entries: ["People:Person"] } }]));
  const noMore = Object.assign({}, m, { entries: m.entries.filter(function (e) { return !e.more && e.list !== "settings" }) });
  nav = drawSidebar(fakeDoc(), noMore, {});
  ok("no Settings entry, nothing else under More: the old More box is drawn for Hidden alone", text(nav).indexOf(LABELS.more) >= 0 && text(nav).indexOf(LABELS.hidden_entries) >= 0);
  console.log(failed ? failed + " failed" : "sidebarhide all passed");
  process.exit(failed ? 1 : 0);
})();
