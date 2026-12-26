// node brain/packages/shell/tests/boardowner_test.js · a board's owner tabs (list_view.board.owner): one tab per record that owes
// the cards, by its id and named by it, so one Person whose name was copied four ways is one tab, and two people who share a
// name stay two; a card with no owner id (or one not read) falls back to the copied name (sub), as before.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const P1 = "01a00000-0000-7000-8000-000000000001", P2 = "01a00000-0000-7000-8000-000000000002";
const flow = { field: "state", stages: { suggested: { kind: "open" }, done: { kind: "final" } } };
const rec = function (id, b) { return { id: id, body: JSON.stringify(Object.assign({ state: "suggested" }, b)) } };
const recs = [
  rec("a1", { title: "One", owner: P1, owner_name: "Ana Example" }), rec("a2", { title: "Two", owner: P1, owner_name: "Anna Example" }),
  rec("a3", { title: "Three", owner: P1, owner_name: "Anaa Example" }), rec("a4", { title: "Four", owner: P1, owner_name: "Ana" }),
  rec("a5", { title: "Five", owner: P2, owner_name: "Ana Example" }), rec("a6", { title: "Six", owner_name: "Ben Example" }),
];
const bv = { name: "title", sub: "owner_name", owner: "owner" }, owners = {}; owners[P1] = "Ana Example"; owners[P2] = "Ana Example (Other Ltd)";
const tabsOf = function (o, own) { const pg = host.boardPage("Actions", flow, recs, bv, "ActionPoint", {}, {}, o, "ActionPoint", null, null, {}, own); return pg.page.p.tabs || [] };
const cardsOf = function (o, own) { const pg = host.boardPage("Actions", flow, recs, bv, "ActionPoint", {}, {}, o, "ActionPoint", null, null, {}, own); return pg.page.kids[0].kids[0].p.items || pg.page.kids[0].kids[0].p.rows || [] };
const t = tabsOf(null, owners);
ok("one Person named four ways is one tab, with its own name and count", t.length === 4 && t[1].label === "Ana Example" && t[1].count === "4", t.map(x => x.label + " " + x.count));
ok("two people who share a name stay two tabs", t.filter(x => /Ana Example/.test(x.label)).length === 2, t.map(x => x.label));
ok("a tab's link carries the owner's id", /ow=01a00000-0000-7000-8000-000000000001/.test(decodeURIComponent(t[1].href)), t[1].href);
ok("a card with no owner id keeps its copied name as a tab", t.some(x => x.label === "Ben Example"), t.map(x => x.label));
const on = tabsOf(P1, owners);
ok("pressed, that owner's tab is on and only its cards stay", on.filter(x => x.on).length === 1 && on.filter(x => x.on)[0].label === "Ana Example" && cardsOf(P1, owners).length === 4, [on.filter(x => x.on), cardsOf(P1, owners).length]);
ok("a card says the owner's name, not the copied one", cardsOf(null, owners).every(c => c.key === "a6" ? c.sub === "Ben Example" : c.key === "a5" ? c.sub === "Ana Example (Other Ltd)" : c.sub === "Ana Example"), cardsOf(null, owners).map(c => c.sub));
const old = tabsOf(null, null);
ok("owners not read: the copied names, as before", old.length === 6 && old.some(x => x.label === "Anaa Example"), old.map(x => x.label));
// the owner's name is read off its record by name first: a Person's title is their job
ok("an owner with a name and a job title is named by its name", host.ownerName({ kind: "Person", name: "Ben Example", title: "Head of Examples" }) === "Ben Example");
ok("an owner with no name, by its title; with neither, none", host.ownerName({ title: "Ops desk" }) === "Ops desk" && host.ownerName({}) === null && host.ownerName(null) === null);
// a card whose name field is empty still draws, named by the missing mark, and the board around it stands
{ let pg = null, err = null; try { pg = host.boardPage("Actions", flow, [rec("b1", {}), rec("b2", { title: "Named" })], bv, "ActionPoint", {}, {}, null, "ActionPoint", null, null, {}, null) } catch (e) { err = String(e) }
  const items = pg ? pg.page.kids[0].kids[0].p.items : [];
  ok("a card with no name draws with the missing mark, and the board stands", !err && items.length === 2 && items[0].name === shellWords().MISSING && items[1].name === "Named", err || items); }
console.log(failed ? failed + " failed" : "boardowner all passed");
process.exit(failed ? 1 : 0);
