// node brain/packages/shell/tests/presence_test.js · the panel says where it is on the person's Pins, and opens what their chat
// asks it to show (ui/presence.js), with a fake window, page and brain
const P = require("../ui/presence.js");
let bad = 0;
const ok = (name, got, want) => { const y = JSON.stringify(got) === JSON.stringify(want === undefined ? true : want); if (!y) bad++; console.log((y ? "ok   " : "FAIL ") + name + (y ? "" : " " + JSON.stringify(got))) };

const A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222", PINS = "33333333-3333-4333-8333-333333333333";

// ── pure ──
ok("here: open, its page, record, heading and the records on screen, each id once and lower case",
  P.here({ search: "?o=" + A, record: A.toUpperCase(), title: "  Larkfield  page ", view: [B, B.toUpperCase(), "not-an-id", A] }, true),
  { kind: "PanelPresence", open: true, page: "?o=" + A, record: A, title: "Larkfield page", view: [B, A] });
ok("here: the page is the panel's own link alone: a sign-in callback's code and state never go in", [P.here({ search: "?code=x&state=y&o=" + A.toUpperCase() }).page, P.here({ search: "?t=Meeting&token=abc" }).page, P.here({ search: "?code=x" }).page, P.here({ search: "?t=<script>" }).page], ["?o=" + A, "?t=Meeting", "/", "/"]);
ok("here: closed says only that", P.here({ search: "?o=" + A }, false), { kind: "PanelPresence", open: false });
ok("here: no record and no heading are left out, never null", P.here({ search: "?t=Meeting" }), { kind: "PanelPresence", open: true, page: "?t=Meeting", view: [] });
ok("here: at most 20 records on screen", P.here({ view: Array.from({ length: 30 }, (_, i) => "00000000-0000-4000-8000-" + String(i).padStart(12, "0")) }).view.length, 20);
ok("showOf: the newest show by fact id; others and pages that are no record id are passed over",
  P.showOf([{ id: 5, at: "2026-12-13T10:00:00Z", body: { kind: "show", page: A, label: "old" } }, { id: 9, at: "2026-12-13T10:01:00Z", body: JSON.stringify({ kind: "show", page: B, highlight: A, label: "look here" }) },
    { id: 12, body: { kind: "show", page: "https://elsewhere.example/" } }, { id: 13, body: { kind: "panel", open: true } }]),
  { n: 9, t: Date.parse("2026-12-13T10:01:00Z"), page: B, highlight: A, label: "look here" });
ok("showOf: none", P.showOf([]), null);
const table = {page:"Meeting", base:"default", hidden:[], columns:[{key:"prep",label:"Prep"}], density:"default"};
ok("open table reports only its own context", P.here({search:"?t=Meeting&w=up", table}).table, table);
ok("stale table excluded on navigation", !P.here({search:"?t=Person",table}).table);
ok("closed panel drops table", !P.here({search:"?t=Meeting",table},false).table);
const dashboard = {...table,page:"home"};
ok("mounted page shares only its route and layout",P.here({search:"?p=home&sv=opaque&state=unused",overview:"home",table:dashboard}),
  {kind:"PanelPresence",open:true,page:"?p=home",view:[],table:dashboard});
ok("navigation drops a stale overview layout",!P.here({search:"?p=chats",overview:"chats",table:dashboard}).table);
ok("a query string cannot declare a mounted page",!P.here({search:"?p=home",table:dashboard}).table);
ok("record detail never borrows a layout",!P.here({search:"?o="+A,record:A,table:dashboard}).table);
const proposal = P.showOf([{id:29, by:A, body:JSON.stringify({kind:"show", by:B, table})}]);
ok("server author and proposed table", [proposal.by,proposal.table], [A,table]);

// ── in a panel ──
function world(pins) {
  let now = 0, timers = [];
  const listeners = {}, docL = {};
  class El {
    constructor(attrs) { this.attrs = attrs || {}; this.cls = new Set(); this.kids = []; this.parentNode = null; this.textContent = ""; this.scrolled = 0 }
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null } setAttribute(k, v) { this.attrs[k] = String(v) }
    get classList() { const c = this.cls; return { add: (k) => c.add(k), remove: (k) => c.delete(k), contains: (k) => c.has(k) } }
    set className(v) { this.cls = new Set(String(v).split(" ").filter(Boolean)) }
    closest() { return this } scrollIntoView() { this.scrolled++ }
    insertBefore(c) { c.parentNode = this; this.kids.unshift(c); return c } removeChild(c) { this.kids.splice(this.kids.indexOf(c), 1); c.parentNode = null }
    get firstChild() { return this.kids[0] || null }
    querySelectorAll() { return this.rows || [] }
  }
  const content = new El(); content.rows = [new El({ "data-record": B }), new El({ href: "/panel?o=" + A })];
  const doc = { hidden: false, body: content, querySelector: (s) => s === ".shell-app-content" ? content : null, createElement: () => new El(),
    addEventListener: (k, f) => { (docL[k] = docL[k] || []).push(f) }, removeEventListener: () => {} };
  const win = { setTimeout: (f, ms) => { timers.push({ at: now + ms, f }); return timers.length }, clearTimeout: (i) => { if (timers[i - 1]) timers[i - 1].f = null },
    addEventListener: (k, f) => { listeners[k] = f }, removeEventListener: () => {} };
  const writes = [], gone = [], quiet = [];
  let facts = [], watcher = null, node = null;   // node: the PanelPresence the fake core holds
  const brain = { whoami: async () => ({ caller: "ME", groups: [{ id: "G", body: { kind: "Group", sign_ins: true } }] }), byId: async (id) => id === "G" ? { id: "G", by: "ME" } : null,
    write: async (ops, opt) => {
      quiet.push(!!(opt && opt.quiet)); writes.push(ops); const o = ops[0];
      if (o.op === "node") { if (node) return { results: [{ id: node.id, rev: node.rev, existing: true }] }; node = { id: "P1", rev: 1, body: o.body, space: o.space, key: o.key }; return { results: [{ id: "P1", rev: 1 }] } }
      if (o.op === "edit") { if (o.rev !== node.rev) { const e = new Error("409"); e.stale = true; throw e } node.rev++; node.body = o.body; return { results: [{ id: node.id, rev: node.rev }] } }
    },
    inSpace: async (key, g) => node && node.key === key && node.space === g ? { id: node.id, rev: node.rev, body: node.body } : null,
    watch: (call, args, f) => { watcher = { args, f }; return () => { watcher = null } },
    v1: async () => ({ nodes: [{ id: PINS, facts }] }) };
  const run = async (ms) => { now += ms; for (const t of timers.slice()) if (t.f && t.at <= now) { const f = t.f; t.f = null; f() } await new Promise((r) => setTimeout(r, 5)) };
  return { doc, win, brain, writes, quiet, content, docL, gone, run, set facts(v) { facts = v }, get watcher() { return watcher }, get node() { return node }, bump: () => { node.rev++ }, make: (g) => { node = { id: "P1", rev: 1, body: { kind: "PanelPresence", open: false }, space: g, key: "shell:presence" } }, pins: () => pins };
}

(async () => {
  { const sb = (groups, by, members) => ({ whoami: async () => ({ caller: "ME", groups: groups }), byId: async (id) => ({ id: id, by: by }), members: async () => members });
    const FLAG = [{ id: "g1", body: "{\"kind\":\"Group\"}" }, { id: "g2", body: { kind: "Group", sign_ins: true } }];
    ok("signIns: the group pages.js finds", await P.signIns(sb(FLAG, "ME", ["ME"])), "g2");
    ok("signIns: a group pages.js does not find: none", await P.signIns(sb(FLAG, "OTHER", ["ME", "OTHER"])), null);
    const tw = world(PINS); tw.brain.byId = async (id) => ({ id: id, by: "OTHER" }); tw.brain.members = async () => ["ME", "OTHER"];
    const ts = P.start({ doc: tw.doc, win: tw.win, brain: tw.brain, pins: tw.pins, where: () => ({ search: "?o=" + A, record: A, title: "Here", view: [] }), go: async () => {} });
    ts.seen(); await tw.run(P.WAIT + 10);
    ok("no group found: the panel's presence goes into no group's key space", tw.writes.filter((o) => o[0].space === "G").length, 0);
    ts.stop && ts.stop(); }
  let w = world(PINS), where = { search: "?o=" + A, record: A, title: "Larkfield", view: [B] };
  let s = P.start({ doc: w.doc, win: w.win, brain: w.brain, pins: w.pins, where: () => where, go: async (id) => { w.gone.push(id) } });
  s.seen(); await w.run(1000);
  ok("nothing is said until the page settles", w.writes.length, 0);
  await w.run(P.WAIT);
  ok("none in their sign-ins group's space yet: nothing is written, so nothing lands where panel_now never reads", w.writes.length, 0);
  w.make("G");
  s.seen(); await w.run(P.WAIT + 10);
  ok("once their MCP side made it there: the panel speaks, by an edit at its rev, quietly",
    [w.writes.map((o) => [o[0].op, o[0].id, o[0].rev, o[0].body.page]), w.quiet], [[["edit", "P1", 1, "?o=" + A]], [true]]);
  s.seen(); await w.run(P.WAIT + 10);
  ok("the same place again: nothing more is written", w.writes.length, 1);
  where = { search: "?t=Meeting", record: null, title: "Meetings", view: [] }; s.seen(); s.seen(); s.seen(); await w.run(P.WAIT + 10);
  ok("a new page, opened three times quickly: its body replaced once, by an edit at the rev it holds", [w.writes.length, w.writes[1][0].op, w.writes[1][0].rev, w.node.body.page, w.node.rev], [2, "edit", 2, "?t=Meeting", 3]);
  w.bump(); where = { search: "?t=Company", record: null, title: "Companies", view: [] }; s.seen(); await w.run(P.WAIT + 10);
  ok("another sign-in edited it first: read at its newest rev before the edit, so no 409, said once", [w.writes.slice(2).map((o) => [o[0].op, o[0].rev]), w.node.body.page], [[["edit", 4]], "?t=Company"]);
  { const n0 = w.writes.length; where = { search: "?t=Person", record: null, title: "People", view: [] }; w.node.body = P.here(where, true); s.seen(); await w.run(P.WAIT + 10);
    ok("one that already says where the panel is (another tab said it): left alone", w.writes.length, n0); }
  w.doc.hidden = true; w.docL.visibilitychange.forEach((f) => f()); await w.run(P.HIDDEN + 10);
  ok("hidden a while: the panel says it is closed", w.node.body, { kind: "PanelPresence", open: false });
  ok("the Pins is followed", w.watcher && w.watcher.args, { key: PINS });

  { const tab = world(PINS);
    tab.make("G");
    const active = P.start({doc:tab.doc,win:tab.win,brain:tab.brain,pins:tab.pins,where:()=>where});
    active.seen(); await tab.run(P.WAIT + 10);
    tab.doc.hidden = true;
    tab.docL.visibilitychange.forEach(f=>f());
    const other = world(PINS);
    const second = P.start({doc:other.doc,win:other.win,brain:tab.brain,pins:other.pins,where:()=>where});
    const initial = tab.node.rev;
    second.seen(); await other.run(P.WAIT + 10);
    ok("an identical foreground tab takes its own revision",tab.node.rev,initial+1);
    await tab.run(P.HIDDEN + 10);
    ok("the hidden tab cannot close its successor",[tab.node.rev,tab.node.body.open],[initial+1,true]);
    tab.doc.hidden = false;
    tab.docL.visibilitychange.forEach(f=>f());
    await tab.run(P.WAIT + 10);
    ok("returning to an unchanged page claims the revision again",tab.node.rev,initial+2);
    second.stop();
    active.stop();
  }

  // a show written before this panel opened is not acted on (the first look takes the newest as the start); a newer one is
  ok("no show was there when the panel opened, but the start is taken", w.gone, []);
  w.facts = [{ id: 3, at: "2000-01-01T00:00:00Z", body: { kind: "show", page: B, highlight: B, label: "old" } }];
  { const w2 = world(PINS); w2.facts = [{ id: 3, at: "2000-01-01T00:00:00Z", body: { kind: "show", page: B, highlight: B, label: "old" } }]; const s2 = P.start({ doc: w2.doc, win: w2.win, brain: w2.brain, pins: w2.pins, where: () => where, go: async (id) => { w2.gone.push(id) } });
    s2.seen(); await w2.run(10); w2.watcher.f(); await w2.run(10);
    ok("a show from before a panel opened: not opened by it", w2.gone, []); }
  w.facts = [{ id: 7, at: new Date(Date.now() + 1000).toISOString(), body: { kind: "show", page: B, highlight: B, label: "This one" } }];
  w.watcher.f(); await w.run(10);
  const row = w.content.rows[0], note = w.content.kids[0];
  ok("a new show: its page opens, its record is marked and scrolled to, its words said over the page",
    [w.gone, row.classList.contains("shell-chat-shown"), row.scrolled, note && note.textContent, note && note.getAttribute("role")], [[B], true, 1, "This one", "status"]);
  w.watcher.f(); await w.run(10);
  ok("the same show read again: not opened twice", w.gone.length, 1);
  await w.run(500); w.docL.pointerdown.forEach((f) => f());
  ok("the person moves: the mark and the words go", [row.classList.contains("shell-chat-shown"), w.content.kids.length], [false, 0]);

  // no Pins yet: nothing is written, nothing followed
  w = world(null); s = P.start({ doc: w.doc, win: w.win, brain: w.brain, pins: w.pins, where: () => where, go: async () => {} });
  s.seen(); await w.run(P.WAIT + 10);
  ok("no Pins and no presence record yet: nothing to follow, nothing written", [w.writes.length, w.watcher], [0, null]);

  // A table before the first pin: use its existing presence, never create Pins to receive a proposal.
  { const fresh = world(null), received = [];
    fresh.make("G");
    fresh.node.id = A;
    fresh.node.body = P.here({search:"?t=Meeting",table});
    const panel = P.start({ doc:fresh.doc, win:fresh.win, brain:fresh.brain, pins:fresh.pins,
      where: () => ({search:"?t=Meeting",table}), go: async id => fresh.gone.push(id),
      preview: (draft, author) => received.push([draft, author]) });
    panel.seen(); await fresh.run(P.WAIT + 10);
    ok("no Pins: one watch on the revision claimed by this tab", [fresh.watcher?.args, fresh.node.rev], [{key:A}, 2]);
    fresh.facts = [{id:1, by:B, body:{kind:"show", page:B}}];
    fresh.watcher.f(); await fresh.run(10);
    ok("a presence never opens a page on a chat's behalf", fresh.gone, []);
    fresh.facts = [{id:2, by:A, body:{kind:"show",table}}];
    fresh.watcher.f(); await fresh.run(10);
    ok("proposal carries the server's author", received, [[table,A]]);
    panel.stop();
    ok("no stream left when the table closes",fresh.watcher,null);
  }

  // one made already (by any sign-in) is read first and only edited: a sign-in the core won't let file there still says where it is
  { const w3 = world(PINS), asked = []; w3.brain.inSpace = async (key, g) => { asked.push([key, g]); return { id: "P9", rev: 4 } };
    w3.brain.write = async (ops, opt) => { w3.writes.push(ops); return { results: [{ id: "P9", rev: 5 }] } };
    const s3 = P.start({ doc: w3.doc, win: w3.win, brain: w3.brain, pins: w3.pins, where: () => ({ search: "?o=" + A, record: A, title: "Larkfield", view: [] }), go: async () => {} });
    s3.seen(); await w3.run(P.WAIT + 10);
    ok("one there already: read at its key in the group's space, then only edited at its rev", [asked, w3.writes.map((o) => [o[0].op, o[0].id, o[0].rev])], [[["shell:presence", "G"]], [["edit", "P9", 4]]]); }
  // a refusal (an open person may not file in the group) stops the writes until the page loads again
  { const w4 = world(PINS); let n = 0; w4.brain.inSpace = async () => ({ id: "P9", rev: 1 });
    w4.brain.write = async (ops) => { n++; const e = new Error("an open person files only within its own"); e.refused = true; throw e };
    let at = { search: "?o=" + A, record: A, title: "Larkfield", view: [] };
    const s4 = P.start({ doc: w4.doc, win: w4.win, brain: w4.brain, pins: w4.pins, where: () => at, go: async () => {} });
    s4.seen(); await w4.run(P.WAIT + 10); at = { search: "?t=Company", record: null, title: "Companies", view: [] }; s4.seen(); await w4.run(P.WAIT + 10);
    ok("refused once: no more writes, however the panel moves", n, 1); }

  // no sign-ins group: the person's own key, made once and then edited
  { const w5 = world(PINS); w5.brain.whoami = async () => ({ groups: [] }); w5.brain.own = async () => null;
    const s5 = P.start({ doc: w5.doc, win: w5.win, brain: w5.brain, pins: w5.pins, where: () => ({ search: "?o=" + A, record: A, title: "Larkfield", view: [] }), go: async () => {} });
    s5.seen(); await w5.run(P.WAIT + 10);
    ok("no sign-ins group: made at the person's own key", w5.writes.map((o) => [o[0].op, o[0].key, o[0].space]), [["node", "shell:presence", undefined]]); }

  console.log(bad ? "presence FAILED " + bad : "presence all ok");
  process.exit(bad ? 1 : 0);
})();
