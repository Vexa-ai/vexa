/* node brain/packages/shell/tests/pages_test.js · a page's boxes, their sentences, its ideas and its suggestions, drawn from
   the made-up page (pages_fixture.js) into a small DOM that refuses markup */
"use strict";
const { LABELS, WORDS } = require("./compiled.js"), fill = (t, o) => Object.keys(o).reduce((s, k) => s.split("{" + k + "}").join(o[k]), t), fixture = require("./pages_fixture.js");
const S = require("../ui/statements.js"), B = require("../ui/boxes.js"), P = require("../ui/pages.js");
let bad = 0;
const ok = (name, got, want) => { const y = JSON.stringify(got) === JSON.stringify(want === undefined ? true : want); if (!y) bad++; console.log((y ? "ok   " : "FAIL ") + name + (y ? "" : " " + JSON.stringify(got))) };

class Node {
  constructor(t) { this.tagName = t; this.className = ""; this.childNodes = []; this.attrs = {}; this.on = {}; this.style = {}; this._t = ""; this.hidden = false }
  get firstChild() { return this.childNodes[0] || null }
  get previousSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) - 1] || null : null }
  get textContent() { return this._t + this.childNodes.map((c) => c.textContent).join("") } set textContent(v) { this.childNodes = []; this._t = String(v) }
  set innerHTML(v) { throw new Error("innerHTML") }
  setAttribute(k, v) { this.attrs[k] = String(v) } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }
  addEventListener(t, f) { this.on[t] = f } click() { if (!this.disabled && this.on.click) this.on.click({ preventDefault() {} }) }
  appendChild(c) { c.parentNode = this; this.childNodes.push(c); return c } insertBefore(c, b) { c.parentNode = this; this.childNodes.splice(this.childNodes.indexOf(b), 0, c); return c }
  removeChild(c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); return c }
  all(cls) { const out = []; (function w(n) { n.childNodes.forEach((c) => { if (c.className.split(" ").includes(cls) || c.tagName === cls) out.push(c); w(c) }) })(this); return out }
  querySelectorAll(s) { return s === ".shell-box" ? this.all("shell-box") : [] }
}
const doc = { createElement: (t) => new Node(t), createElementNS: (n, t) => new Node(t), createTextNode: (t) => { const n = new Node("#text"); n._t = String(t); return n } };
const X = (F) => ({ doc, brain: F.brain, W: WORDS.sentences || WORDS.SENTENCES, L: LABELS, MISSING: WORDS.missing, now: () => F.now, href: F.brain.href,
  full: (t) => (Number.isNaN(Date.parse(t)) ? null : new Date(t).toISOString().slice(0, 16)), day: (t) => String(t).slice(0, 10), time: (ms) => new Date(ms).toISOString().slice(11, 16) });
const NOW = Date.parse("2026-12-11T14:10:00Z"), start = () => { B.forget(); P.forget(); const F = fixture({ now: NOW }); return { F, x: X(F) } };
const texts = (n, c) => n.all(c).map((y) => y.textContent), settle = () => new Promise((r) => setTimeout(r, 20));
const boxOf = async (key, change) => { const { F, x } = start(); if (change) change(F, x); const e = B.box(x, F.ids[key]); await e.shellReady; return { e, F, x } };

(async () => {
  const { F: F0, x: x0 } = start(), W = x0.W;
  ok("every word is there", ["box_true", "box_false", "box_cant", "box_checked", "box_history", "box_none", "idea_build", "idea_no", "next_title", "next_will", "next_do"].filter((k) => !W[k]), []);

  // rows, pure
  const r = (o) => ({ id: "x", body: o });
  ok("groups: biggest first", B.groups([r({ a: "p" }), r({ a: "q" }), r({ a: "q" })], { by: "a" }).map((g) => g.key), ["q", "p"]);
  ok("groups: listed values keep their order", B.groups([r({ a: "p" }), r({ a: "q" }), r({ a: "q" })], { by: "a", values: [{ value: "p" }, { value: "q" }] }).map((g) => g.key), ["p", "q"]);
  ok("groups: too few are left out", B.groups([r({ a: "p" }), r({ a: "q" }), r({ a: "q" })], { by: "a", least: 2 }).map((g) => g.key), ["q"]);
  {   // an anomaly rule (no shoots while watered): the beds whose share is at least share_min, worst first
    const R = (acct, bad) => r({ bed: acct, watered: true, outcome: "sown", shoots: bad ? 0 : 12 });
    const rows = [R("303", 1), R("303", 1), R("303", 1), R("303", 0), R("101", 1), R("101", 0), R("101", 0), R("101", 0), R("202", 1), R("202", 1), R("202", 0)];
    const rule = { by: "bed", share: { outcome: "sown", shoots: 0 }, share_min: 50, sort: "most" };
    ok("groups: share_min leaves out the beds under it; most puts the worst first", B.groups(rows, rule).map((g) => g.key), ["303", "202"]);
    ok("groups: least is the floor before the share", B.groups(rows, Object.assign({ least: 4 }, rule)).map((g) => g.key), ["303"]);
    ok("groups: share_min with no share leaves everyone in", B.groups(rows, { by: "bed", share_min: 50 }).length, 3);
    ok("groups: a share_min past 100 is no threshold", B.groups(rows, Object.assign({}, rule, { share_min: 500 })).length, 3);
  }
  ok("groups: the worst first", B.groups([r({ a: "q", k: 1 }), r({ a: "q", k: 1 }), r({ a: "p", k: 0 })], { by: "a", sort: "least", share: { k: 1 } }).map((g) => g.key), ["p", "q"]);
  ok("groups: a key called constructor is a key", B.groups([r({ a: "constructor" })], { by: "a" }).length, 1);
  const seen = [], one = B.scale([r({ o: "m" }), r({ o: "n" })], { split: "o" }, seen), two = B.scale([r({ o: "n" })], { split: "o" }, seen);
  ok("a value keeps its colour when another has gone", one.filter((v) => v.key === "n")[0].cls, two.filter((v) => v.key === "n")[0].cls);
  ok("a value's own tone", B.scale([], { split: "o", values: [{ value: "in", tone: "good" }, { value: "x", tone: "indigo" }] }, []).map((v) => v.cls), ["shell-tone-good", "shell-tone-1"]);
  const H = B.buckets([r({ at: "2026-12-11T12:30:00Z" })], { every: "hour" }, { time: "at", hours: 3 }, NOW);
  ok("an hour each, the empty ones too", H.map((b) => b.rows.length), [0, 1, 0, 0].slice(0, H.length)); ok("as many as its hours", H.length, 4);
  ok("a time that can't be read gives no columns", B.buckets([r({ at: "soon" })], { every: "hour" }, { time: "at", hours: 3 }, NOW), null);
  ok("a preset narrows", B.narrowed({ kind: "K", where: 1, hours: 2 }, { where: 2, hours: 9 }), { kind: "K", where: { all: [1, 2] }, hours: 9 });
  ok("a preset may be an earlier time", B.narrowed({ kind: "K", hours: 168 }, { hours: 336, before: 168 }), { kind: "K", hours: 336, before: 168 });
  ok("columns end where the window does", B.buckets([r({ at: "2026-12-11T12:30:00Z" })], { every: "hour" }, { time: "at", hours: 3, before: 1 }, NOW).length, 3);
  ok("axis tops", [1, 3, 11, 47].map(B.clean), [2, 5, 20, 50]);
  // a column a calendar month or week: the empty ones too, the running one marked now
  const M = B.buckets([r({ at: "2026-10-03T09:00:00Z" }), r({ at: "2026-10-30T09:00:00Z" }), r({ at: "2026-12-02T09:00:00Z" })], { every: "month" }, { time: "at", hours: 2160 }, NOW);
  ok("a month each, from the window's first to now, the empty ones too", [M.map((b) => new Date(b.at).toISOString().slice(0, 7)), M.map((b) => b.rows.length)], [["2026-09", "2026-10", "2026-11", "2026-12"], [0, 2, 0, 1]]);
  ok("only the running month is now", M.map((b) => b.now), [false, false, false, true]);
  ok("a month the window starts inside says from when", M.map((b) => b.from && new Date(b.from).toISOString().slice(0, 10)), ["2026-09-12", null, null, null]);
  const Wk = B.buckets([r({ at: "2026-12-07T00:30:00Z" }), r({ at: "2026-12-06T23:30:00Z" })], { every: "week" }, { time: "at", hours: 336 }, NOW);
  ok("a week runs from Monday", [Wk.map((b) => new Date(b.at).toISOString().slice(0, 10)), Wk.map((b) => b.rows.length)], [["2026-11-23", "2026-11-30", "2026-12-07"], [0, 1, 1]]);
  // parts by a where: a row is the first part it meets, so the parts add up to the rows
  const pw = { values: [{ label: "Came up", where: { got: { ge: 1 } }, tone: "good" }, { label: "Sown, not up", where: { sent: { ge: 1 } }, tone: "wait" }, { label: "Never sown", where: { sent: 0 }, tone: "off" }] };
  const rowsW = [r({ sent: 2, got: 1 }), r({ sent: 1, got: 0 }), r({ sent: 0, got: 0 }), r({ sent: 0, got: 0 })], scW = B.scale(rowsW, pw, []);
  ok("parts by a where: their words and tones, no field needed", [scW.map((v) => v.label), scW.map((v) => v.cls)], [["Came up", "Sown, not up", "Never sown"], ["shell-tone-good", "shell-tone-wait", "shell-tone-off"]]);
  ok("parts by a where: each row counted once, in the first it meets", B.parts(rowsW, pw, scW).map((p) => p.n), [1, 1, 2]);
  const vbox = { ask: { kind: "K" }, every: "month", views: [{ label: "By month", set: { every: "month" } }, { label: "By week", set: { every: "week", ask: { kind: "X" } } }] };
  ok("a view sets how rows are drawn, never what is asked", [B.viewed(vbox, 1).every, B.viewed(vbox, 1).ask.kind, B.viewed(vbox, 0).every, B.viewed(vbox, 5).every], ["week", "K", "month", "month"]);
  let asked = null; await S.ask(async (a) => { asked = a; return { results: [] } }, { kind: "K", time: "at", window: 2 });
  ok("a window is asked of the core, with records that have no time", JSON.stringify(asked.where).includes('"past_within"') && JSON.stringify(asked.where).includes('"missing"'));
  ok("what is outside a window isn't counted", S.within({ rows: [r({ at: "2026-12-11T13:30:00Z" }), r({ at: "2026-12-11T08:00:00Z" })] }, { time: "at", hours: 2 }, NOW).rows.length, 1);

  // each look
  let b = await boxOf("getin"), bars = b.e.all("shell-bars")[0];
  const n7 = b.e.all("shell-bar-n").map((y) => +/of ([\d,]+)/.exec(y.textContent)[1].replace(",", "")).reduce((p, q) => p + q);
  ok("stacked bars: counts are the rows'", n7, Object.values(b.F.records).filter((y) => y.body.kind === "Sowing" && Date.parse(y.body.at) >= NOW - 168 * 36e5).length);
  ok("a legend of every value met", texts(b.e, "shell-legend")[0], "Came upEaten by slugsLost to frostRotted");
  ok("a group takes its word from the values too, and the legend has only what is split", [texts(b.e, "shell-bar-name")[0], /tray/.test(texts(b.e, "shell-legend")[0])], ["Seed tray", false]);
  ok("every mark says its value", bars.all("shell-bar-part").every((y) => /\d+%/.test(y.getAttribute("aria-label"))));
  ok("the chosen preset is pressed", b.e.all("shell-seg-b").map((y) => y.getAttribute("aria-pressed")), ["true", "false"]);
  b.e.all("shell-seg-b")[1].click(); await settle();
  const n30 = b.e.all("shell-bar-n").map((y) => +/of ([\d,]+)/.exec(y.textContent)[1].replace(",", "")).reduce((p, q) => p + q);
  ok("another preset reads again", n30 > n7 && b.e.all("shell-seg-b")[1].getAttribute("aria-pressed") === "true");
  b = await boxOf("who"); ok("a table of groups: squares, and who it is opens", [b.e.all("shell-square").length > 10, b.e.all("shell-group-link").every((y) => y.tagName === "a"), /^\d+ of \d+$/.test(texts(b.e, "td")[1])], [true, true, true]);
  b = await boxOf("now"); ok("a table of records, newest first, a few until pressed", [b.e.all("tbody")[0].childNodes.length, b.e.all("shell-box-all").length], [8, 1]);
  { // link: a row's name opens the record its link field names, else the row itself
    const lk = await boxOf("now", (F) => { let i = 0; Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") r.body.link = "acct"; if (r.body.kind === "Sowing" && i++ % 2 === 0) r.body.acct = F.root }) });
    const hrefs = lk.e.all("tbody")[0].all("shell-group-link").map((y) => y.getAttribute("href"));
    ok("link: a row's name opens what its link field names, a row without one opens itself", [hrefs.some((h) => h === "#" + lk.F.root), hrefs.some((h) => h !== "#" + lk.F.root && /^#/.test(h))], [true, true]); }
  b.e.all("shell-box-all")[0].click(); ok("all of them once pressed", b.e.all("tbody")[0].childNodes.length > 8);
  ok("columns: one an hour", (await boxOf("hours")).e.all("shell-col").length, 25);
  ok("dots: one a group", (await boxOf("less", (F) => { F.records[F.ids.less].at = F.ago(1) })).e.all("shell-point").length > 5);
  ok("being built: no numbers", [(await boxOf("build")).e.all("shell-box-building").length, (await boxOf("build")).e.all("shell-cant").length], [1, 0]);

  // can't check
  b = await boxOf("text"); ok("a refused question is Can't check, with no number", [b.e.all("shell-cant").length, b.e.all("shell-chart").length], [1, 0]);
  b = await boxOf("getin", (F) => { const f = F.brain.find; F.brain.find = async (a) => Object.assign(await f(a), { left_out: true }) }); ok("records left out: Can't check, no bars", [b.e.all("shell-cant").length, b.e.all("shell-bars").length], [1, 0]);
  b = await boxOf("getin", (F) => { let n = 0; F.brain.find = async () => ({ results: Array.from({ length: 50 }, () => ({ id: "r" + ++n, body: { kind: "Sowing", at: new Date(NOW - 1000).toISOString(), outcome: "in", sown_in: "pot" } })), cursor: "more" + n }) }); ok("past the cap: Can't check, no bars", [b.e.all("shell-cant").length, b.e.all("shell-bars").length], [1, 0]);
  b = await boxOf("why", (F) => { F.brain.find = async () => { throw new Error("403") } });
  ok("sentences that can't be checked never look true", [b.e.all("shell-says-good").length, b.e.all("shell-say-true").length, b.e.all("shell-says-state")[0].className.includes("cant")], [0, 0, true]);
  b = await boxOf("tries", (F) => { F.records[F.ids["s:worth"]].body.fresh = 1; F.brain.find = async () => ({ results: [] }) }); ok("no rows and nothing checked: Can't check, not none", [b.e.all("shell-empty").length, b.e.all("shell-cant").length > 0], [0, true]);
  b = await boxOf("tries", (F) => { Object.assign(F.records[F.ids.tries].body, { share: {}, values: [], split: "", link: "" }) }); ok("a field said as none is none", /%/.test(b.e.all("shell-bar-n")[0].textContent), false);
  b = await boxOf("why", (F) => { F.brain.about = async () => { throw new Error("gone") } }); ok("a box that can't be read says so", b.e.all("shell-cant").length, 1);
  b = await boxOf("why", (F) => { delete F.records[F.ids.why] }); ok("a box that isn't there is hidden", b.e.hidden);

  // sentences
  b = await boxOf("why");
  ok("true, false and the conclusion", b.e.all("shell-say").map((y) => y.getAttribute("data-key") + (y.className.includes("false") ? " false" : "")), ["more", "ours", "quiet false", "so"]);
  ok("a false one is struck through", b.e.all("shell-say-false")[0].tagName, "s");
  ok("its numbers are filled", /6 of the last 24/.test(b.e.all("shell-say")[0].textContent));
  ok("history and records start folded", [b.e.all("shell-says-log").length, b.e.all("shell-behind").length], [0, 0]);
  b.e.all("shell-say")[0].click(); ok("pressed: the records behind it, each a link", [b.e.all("shell-behind-row").length, b.e.all("shell-behind-row").every((y) => y.getAttribute("href"))], [6, true]);
  b.e.all("shell-say")[3].click(); ok("a conclusion shows what it rests on", b.e.all("shell-behind-rests")[0].childNodes.length, 2);
  const rw = b.e.all("shell-say-redone"); ok("a rewritten sentence says so, small, and when", [rw.length, rw[0].textContent], [1, fill(W.box_rewritten_on, { d: b.x.day(b.F.ago(3)) })]);
  ok("its old words start folded", b.e.all("shell-say-was").length, 0);
  rw[0].click(); ok("a press shows them, struck, with no unfilled place", [b.e.all("shell-say-was").length, b.e.all("shell-say-was")[0].childNodes[0].tagName, /\{/.test(texts(b.e, "shell-say-was")[0])], [1, "s", false]);
  b.e.all("shell-say-redone")[0].click(); ok("and folds again", b.e.all("shell-say-was").length, 0);
  b.e.all("shell-says-history")[0].click(); await settle(); ok("history unfolds, with no unfilled place", [b.e.all("shell-says-log")[0].childNodes.length, /\{/.test(b.e.all("shell-says-log")[0].textContent)], [3, false]);
  b.F.add({ kind: "Sowing", name: "x", outcome: "in", at: new Date(NOW).toISOString() });
  for (const k of Object.keys(b.F.records)) if (b.F.records[k].body.outcome === "slugs") b.F.records[k].body.outcome = "in";
  B.asker({}); const again = B.box(Object.assign({}, b.x, { brain: Object.assign({}, b.F.brain) }), b.F.ids.why); await again.shellReady;
  ok("one true until its records change, its conclusion falls with it", again.all("shell-say-false").filter((y) => y.tagName === "s").map((y) => y.getAttribute("data-key")), ["more", "quiet", "so"]);

  // the page
  let { F, x } = start(), JOB = { title: "Build this box", how: "Build it." }, c = P.concerns(x, F.root, JOB); await c.shellReady; await Promise.all(c.all("shell-box").map((e) => e.shellReady));
  ok("concerns in their order", texts(c, "shell-concern-title"), ["What came up this week?", "What eats the seedlings?", "Is the new compost worth it?", "Which beds lag behind?", "Is there enough to pick?", "Can we sow more next spring?"]);
  ok("one with no box says so", texts(c, "shell-concern-none"), [W.box_none]);
  ok("ideas are small, not boxes", [c.all("shell-idea").length, c.all("shell-box").length], [3, 9]);
  c.all("shell-idea-press")[0].click(); ok("an idea's first press writes nothing", [F.writes.length, c.all("shell-ref-move").length], [0, 2]);
  c.all("shell-ref-move")[0].click(); await settle();
  ok("its second moves it to building, and says so", [F.writes.length, F.writes[0][0].patch, F.writes[0][1].body], [1, [{ path: ["stage"], old: "proposed", "new": "building" }], { kind: "moved", to: "building", why: "pressed", move: "build" }]);
  ok("and makes the job that builds it, about the box, filed nowhere", F.writes[0].slice(2), [{ op: "node", as: "j", body: { kind: "AgentJob", title: JOB.title, role: "any", how: JOB.how, about: F.ids.idea1, stage: "waiting" } }, { op: "link", src: "j", dst: F.ids.idea1, kind: 103 }]);
  ok("and it is a box now", [c.all("shell-idea").length, c.all("shell-box").length], [2, 10]);
  { // with a sign-ins group, the job is filed in its key space: any sign-in's agent sees it; only the caller's own
    // group counts: made by the caller, or every other member a Person with the caller's email
    const pressIn = async (groups, recs, members) => {
      const s2 = start(); const b = s2.F.brain, byId0 = b.byId;
      b.whoami = async () => ({ caller: "me", node: { body: "{\"kind\":\"Person\",\"email\":\"Me@Example.test\"}" }, groups: groups });
      b.byId = async (id) => recs[id] !== undefined ? JSON.parse(JSON.stringify(recs[id])) : byId0(id);
      b.members = async (id) => members[id] || [];
      const c2 = P.concerns(s2.x, s2.F.root, JOB); await c2.shellReady; c2.all("shell-idea-press")[0].click(); c2.all("shell-ref-move")[0].click(); await settle();
      return s2.F.writes[0];
    };
    const flag = (id) => ({ id: id, body: "{\"kind\":\"Group\",\"sign_ins\":true}" });
    let w = await pressIn([{ id: "g-other", body: { kind: "Group" } }, flag("g-me")], { "g-me": { id: "g-me", by: "me", body: { kind: "Group", sign_ins: true } } }, {});
    ok("sign-ins group the caller made: the job is made in its key space, at a key of its own", [w[2].space, /^agentjob:/.test(w[2].key), w[2].as, w[2].body.kind, w[3].src], ["g-me", true, "j", "AgentJob", "j"]);
    w = await pressIn([flag("g-op")], { "g-op": { id: "g-op", by: "op", vouched: true, body: {} } }, {});
    ok("written by the operator, vouched: counts", w[2].space, "g-op");
    w = await pressIn([flag("g-mine")], { "g-mine": { id: "g-mine", by: "op", vouched: false, body: {} }, "p-web": { id: "p-web", by: "op", body: { kind: "Person", email: "me@example.test" } } }, { "g-mine": ["me", "p-web"] });
    ok("same email, not vouched: does not count", w[2].space || null, null);
    w = await pressIn([flag("g-team"), flag("g-mine")], { "g-team": { id: "g-team", by: "boss", body: {} }, "p-mate": { id: "p-mate", by: "boss", body: { kind: "Person", email: "mate@example.test" } },
      "g-mine": { id: "g-mine", by: "me", body: {} } }, { "g-team": ["me", "p-mate"] });
    ok("a team group flagged sign_ins (someone else in it) is skipped; the caller's own one is taken", w[2].space, "g-mine");
    w = await pressIn([flag("g-team")], { "g-team": { id: "g-team", by: "boss", body: {} }, "p-mate": { id: "p-mate", by: "boss", body: { kind: "Person", email: "mate@example.test" } } }, { "g-team": ["me", "p-mate"] });
    ok("only a team group flagged: the job is filed nowhere, as before", [w[2].space || null, w[2].key || null], [null, null]);
    w = await pressIn([flag("g-x")], { "g-x": { id: "g-x", by: "boss", body: {} }, "p-hidden": null }, { "g-x": ["p-hidden"] });
    ok("a member the caller can't read: not own, filed nowhere", w[2].space || null, null);
  }
  c.all("shell-idea-press")[0].click(); c.all("shell-ref-move")[1].click(); await settle(); ok("not needed: gone", [c.all("shell-idea").length, F.records[F.ids.idea2].body.stage], [1, "removed"]);
  c.all("shell-idea-press")[0].click(); F.brain.refuse = true; c.all("shell-ref-move")[0].click(); await settle();
  ok("a refused press says so and can be pressed again", [c.all("shell-ref-said")[0].hidden, c.all("shell-ref-move")[0].disabled], [false, false]);

  ({ F, x } = start()); let s = P.nextsteps(x, F.root, "Call {tool} once with {inputs}."); await s.shellReady;
  ok("what to do next: one whose reason fell is not shown", s.all("shell-todo").map((y) => y.all("shell-todo-title")[0].childNodes[0].textContent), ["Ring the beds with copper", "Wait between sowings", "Find out why some beds stay bare", "Read the rotted ones"]);
  ok("each says the boxes it is because of", texts(s, "shell-todo-box"), ["What happened to the seedlings?", "Does sowing again pay?", "Which beds stay bare", "What happened to the seedlings?"]);
  ok("one already running can't be pressed", s.all("shell-todo")[2].all("button").length, 0);
  const todo = () => s.all("shell-todo")[0]; todo().all("button")[0].click();
  ok("a first press writes nothing and shows every input", [F.writes.length, texts(todo(), "dd").length, /Half of new beds/.test(todo().textContent)], [0, 4, true]);
  ok("no prompt to copy", s.all("textarea").length, 0);
  todo().all("shell-ref-move-main")[0].click(); await settle();
  ok("the second press writes what it showed", [F.writes.length, F.writes[0].length, F.writes[0][0].patch[0]["new"], F.writes[0][2].body.kind, F.writes[0][2].body.tool, F.writes[0][2].body.inputs.share], [1, 5, "running", "pressed", "start_test", "Half of new beds"]);
  ok("the job says the tool and the inputs it showed", F.writes[0][3].body.how, "Call start_test once with " + JSON.stringify(F.records[F.ids.n1].body.inputs) + ".");
  { // only the operator's or its group's Suggestions are drawn, as the core's /v1/who says
    const titles = () => s.all("shell-todo").map((y) => y.all("shell-todo-title")[0].childNodes[0].textContent), t1 = () => F.records[F.ids.n1].body.title;
    P.forget(); ({ F, x } = start()); F.records[F.ids.n1].by = "0b0b0b0b-0000-4000-8000-00000000000b"; s = P.nextsteps(x, F.root); await s.shellReady;
    ok("a Suggestion someone else wrote is not drawn", [titles().length, titles().indexOf(t1())], [3, -1]);
    P.forget(); ({ F, x } = start()); const mb = F.add({ kind: "Person", name: "Member" }); F.group[mb] = true; F.records[F.ids.n1].by = mb; s = P.nextsteps(x, F.root); await s.shellReady;
    ok("one a member of the operator's group wrote is drawn (the core says so)", titles().indexOf(t1()) >= 0, true);
    P.forget(); ({ F, x } = start()); const ag = F.add({ kind: "Person", name: "Agent", agent: true }); F.records[F.ids.n1].by = ag; s = P.nextsteps(x, F.root); await s.shellReady;
    ok("a record body saying agent counts for nothing: not drawn", titles().indexOf(t1()), -1);
    P.forget(); ({ F, x } = start()); F.brain.who = async () => { throw new Error("403") }; s = P.nextsteps(x, F.root); await s.shellReady;
    ok("no answer from the core: nothing is drawn", titles().length, 0);
    P.forget(); ({ F, x } = start()); delete F.brain.who; s = P.nextsteps(x, F.root); await s.shellReady;
    ok("with no core door to ask, nothing is drawn", titles().length, 0);
    P.forget();
  }
  ({ F, x } = start()); s = P.nextsteps(x, F.root); await s.shellReady; todo().all("button")[0].click(); ok("with nothing to do it, there is no Do it", s.all("shell-ref-move-main").length, 0);
  c = P.concerns(x, F.root); await c.shellReady; c.all("shell-idea-press")[0].click(); ok("with nothing to build it, an idea can only go", c.all("shell-ref-move").map((y) => y.textContent), [W.idea_no]);
  ({ F, x } = start()); s = P.nextsteps(x, F.root); await s.shellReady; const last = () => s.all("shell-todo")[3]; last().all("button")[0].click();
  ok("no tool: its brief is shown as what will happen", texts(last(), "dd"), [F.records[F.ids.n5].body.inputs.brief]);
  last().all("shell-ref-move-main")[0].click(); await settle(); ok("and is what the job is told", [F.writes[0][3].body.how, F.writes[0][2].body.tool], [F.records[F.ids.n5].body.inputs.brief, ""]);
  ({ F, x } = start()); Object.assign(F.records[F.ids.n5].body, { next: "The bed has been dug over." }); F.records[F.ids.n3].body.next = "Asked"; F.records[F.ids.n5].body.inputs.about = "Mint Bed"; s = P.nextsteps(x, F.root); await s.shellReady;
  ok("one that came back says why, one that runs doesn't", texts(s, "shell-todo-next"), ["The bed has been dug over."]);
  last().all("button")[0].click(); last().all("shell-ref-move-main")[0].click(); await settle(); ok("the job is told every input shown", F.writes[0][3].body.how, F.records[F.ids.n5].body.inputs.brief + "\nAbout: Mint Bed");
  // its press says the Shell's Look, never the suggestion's own words, and opens it; Not now puts it away; open, one way to close, the plain summary first, the rest behind Details
  ({ F, x } = start()); Object.assign(F.records[F.ids.n1].body, { press: "Try the pause", plain: "Half of new beds wait three days; you see how many come up." }); s = P.nextsteps(x, F.root, "Call {tool} once with {inputs}."); await s.shellReady;
  ok("its press says Look, never its own words, and Not now beside it", todo().all("button").map((y) => y.textContent), [W.next_look, W.next_not_now]);
  ok("one with no act of its own still opens", s.all("shell-todo")[1].all("button")[0].textContent, W.next_look);
  todo().all("button")[0].click();
  ok("open: the summary first, the tool behind Details, one close", [todo().all("shell-todo-reason")[0].textContent, todo().all("shell-todo-details").length, todo().all("shell-todo-details")[0].all("dd").length > 0,
     todo().all("button").filter((y) => y.textContent === x.L.close).length, todo().all("button").map((y) => y.textContent)], ["Half of new beds wait three days; you see how many come up.", 1, true, 0, [W.next_do, x.L.cancel]]);
  ok("open: the exact words its job is told, out of Details, right above Do it", [todo().all("shell-todo-says").length, todo().all("shell-todo-details")[0].all("shell-todo-says").length, todo().all("shell-todo-says")[0].textContent], [1, 0, "Call start_test once with " + JSON.stringify(F.records[F.ids.n1].body.inputs) + "."]);
  ({ F, x } = start()); Object.assign(F.records[F.ids.n1].body, { press: "Ring {slugs} of them", plain: "{slugs} of the last {all} were eaten by slugs.", why: "Because {nope} happened." }); s = P.nextsteps(x, F.root, "Call {tool} once with {inputs}."); await s.shellReady;
  ok("press: its own words never reach the button", todo().all("button")[0].textContent, W.next_look);
  todo().all("button")[0].click();
  ok("plain: {slugs} and {all} filled; a why whose count isn't there is never shown with a hole", [/^\d+ of the last \d+ were eaten by slugs\.$/.test(todo().all("shell-todo-reason")[0].textContent), todo().textContent.includes("{nope}")], [true, false]);
  ({ F, x } = start()); s = P.nextsteps(x, F.root); await s.shellReady; todo().all("button")[1].click(); await settle();
  ok("Not now withdraws it, and says so", [F.writes.length, F.writes[0][0].patch[0]["new"], F.writes[0][2].body.kind], [1, "withdrawn", "not_now"]);
  // a running one says what its job is doing, from the job's own record, never “Running” when nothing runs it
  const run = () => s.all("shell-todo").filter((y) => y.all("shell-todo-job").length)[0], jobAt = (F, stage, min, next) => { const j = F.link(F.add({ kind: "AgentJob", title: "t", role: "any", how: "h", stage, next }), F.ids.n3); F.records[j].at = new Date(F.now - min * 6e4).toISOString(); return j };
  ({ F, x } = start()); s = P.nextsteps(x, F.root); await s.shellReady; ok("no job: waiting for your Claude", run().all("shell-todo-job")[0].textContent, W.job_waiting);
  ({ F, x } = start()); jobAt(F, "claimed", 10); s = P.nextsteps(x, F.root); await s.shellReady; ok("claimed: working, started when", run().all("shell-todo-job")[0].textContent, fill(W.job_claimed, { t: x.time(F.now - 10 * 6e4) }));
  ({ F, x } = start()); jobAt(F, "claimed", 45); s = P.nextsteps(x, F.root); await s.shellReady; ok("claimed with no write for 30 min: stuck", run().all("shell-todo-job")[0].textContent, fill(W.job_stuck, { t: x.time(F.now - 45 * 6e4) }));
  ({ F, x } = start()); jobAt(F, "waiting", 90); jobAt(F, "failed", 5, "No access to the beds."); s = P.nextsteps(x, F.root); await s.shellReady; ok("the newest job counts: failed, and why", run().all("shell-todo-job")[0].textContent, fill(W.job_failed, { why: "No access to the beds." }));
  ({ F, x } = start()); const ab = F.brain.about; F.brain.about = async (ids, kinds) => { if (kinds.indexOf("AgentJob") >= 0) throw new Error("403"); return ab(ids, kinds) }; s = P.nextsteps(x, F.root); await s.shellReady;
  ok("its job couldn't be read: Can't check, never a guess that it waits", run().all("shell-todo-job")[0].textContent, W.box_cant + " · " + W.box_why_refused);
  { const b2 = await boxOf("build", (F) => { const j = F.link(F.add({ kind: "AgentJob", title: "Build this box", role: "any", how: "h", stage: "claimed" }), F.ids.build); F.records[j].at = new Date(F.now - 5 * 6e4).toISOString() });
    ok("a box at building says its job's state too", texts(b2.e, "shell-box-building"), [fill(W.job_claimed, { t: b2.x.time(b2.F.now - 5 * 6e4) })]); }
  ({ F, x } = start()); F.brain.find = async () => { throw new Error("403") }; s = P.nextsteps(x, F.root, "Call {tool} once with {inputs}."); await s.shellReady;
  ok("a reason that can't be checked is said, not hidden", s.all("shell-todo").filter((y) => y.textContent.includes(W.box_cant)).length, 4);
  ({ F, x } = start()); ["n1", "n2", "n3", "n5"].forEach((k) => { F.records[F.ids[k]].body.stage = "done" }); s = P.nextsteps(x, F.root, "Call {tool} once with {inputs}."); await s.shellReady; ok("nothing to do: nothing shown", s.hidden);
  // looked at: two seconds in view, the tab in front, after a scroll, key or click
  const look = (edit) => {
    const win = { obs: [], timers: [], on: {}, innerHeight: 800, setInterval() {}, clearInterval() {}, setTimeout(f) { win.timers.push(f); return win.timers.length }, clearTimeout(i) { win.timers[i - 1] = null },
      addEventListener(k, f) { (win.on[k] = win.on[k] || []).push(f) }, IntersectionObserver: function (cb) { const o = { cb, observe(e) { o.e = e }, disconnect() { o.gone = true } }; win.obs.push(o); return o } };
    const d = Object.assign({}, doc, { defaultView: win, hidden: false, hasFocus: () => true, addEventListener() {} });
    const { F, x } = start(); if (edit) edit(F); const y = Object.assign({}, x, { doc: d });
    const show = (o, v) => o.cb([{ isIntersecting: v, intersectionRatio: v ? 1 : 0 }]), tick = () => { const t = win.timers.splice(0); t.forEach((f) => f && f()) }, act = () => (win.on.scroll || []).forEach((f) => f());
    return { F, x: y, win, show, tick, act, d };
  };
  {
    let L = look();
    let e1 = B.box(L.x, L.F.ids.getin); e1.isConnected = true; await e1.shellReady; const o = L.win.obs[0];
    L.show(o, true); L.tick(); await settle(); ok("in view two seconds, but nothing done yet: not looked at", L.F.writes.length, 0);
    L.act(); await settle(); ok("a box looked at three hours ago isn't written again", L.F.writes.length, 0);
    L = look((F) => { F.records[F.ids.getin].at = F.ago(30) }); e1 = B.box(L.x, L.F.ids.getin); e1.isConnected = true; await e1.shellReady;
    L.act(); L.show(L.win.obs[0], true); L.show(L.win.obs[0], false); L.tick(); await settle(); ok("out of view before two seconds: not looked at", L.F.writes.length, 0);
    L.show(L.win.obs[0], true); L.d.hidden = true; L.tick(); await settle(); ok("a tab behind another: not looked at", L.F.writes.length, 0);
    L.d.hidden = false; L.act(); await settle();
    ok("looked at a day later: the box is written, as saw_box does, with today", [L.F.writes.length, L.F.writes[0][0].op, L.F.writes[0][0].patch[0].path, /^\d{4}-\d\d-\d\d$/.test(L.F.writes[0][0].patch[0].set) && "string", L.F.writes[0][0].rev], [1, "edit", ["seen_on"], "string", 1]);
    L.act(); await settle(); ok("once", L.F.writes.length, 1);
    L = look((F) => { F.records[F.ids.build].at = F.ago(300) }); e1 = B.box(L.x, L.F.ids.build); e1.isConnected = true; await e1.shellReady; L.act(); L.show(L.win.obs[0], true); L.tick(); await settle();
    ok("never while it is being built", L.F.writes.length, 0);

    L = look((F) => { F.records[F.ids.why].at = F.ago(480) }); e1 = B.box(L.x, L.F.ids.why); e1.isConnected = true; await e1.shellReady;
    ok("not looked at for 14 days: it says so, and its rows aren't read", [texts(e1, "shell-box-unused")[0], e1.all("shell-says").length], [fill(L.x.W.box_unused, { d: L.x.day(L.F.ago(480)) }), 0]);
    L.act(); L.show(L.win.obs[0], true); L.tick(); ok("seen again: checking", texts(e1, "shell-box-checking"), [L.x.W.box_checking]);
    await settle(); await settle();
    ok("then drawn, and what no longer holds is struck and said", [e1.all("shell-say-false").length, e1.all("shell-box-checking").length, texts(e1, "shell-box-unused")], [1, 0, [L.x.W.box_rewrite]]);
    ok("and its look is written", L.F.writes.length, 1);
    L = look((F) => { F.records[F.ids.who].at = F.ago(400); F.brain.find = async () => { throw new Error("403") } }); e1 = B.box(L.x, L.F.ids.who); e1.isConnected = true; await e1.shellReady;
    L.act(); L.show(L.win.obs[0], true); L.tick(); await settle(); await settle();
    ok("seen again, but its rows can't be read: says when it was last checked", texts(e1, "shell-box-unused"), [fill(L.x.W.box_recheck_cant, { d: L.x.day(L.F.ago(400)) })]);
    ({ F, x } = start()); c = P.concerns(x, F.root); await c.shellReady; ok("a page with some boxes looked at says nothing at its top", c.all("shell-concerns-unused").length, 0);
    ({ F, x } = start()); Object.values(F.records).forEach((r) => { if (r.body.kind === "Box") r.at = F.ago(24 * 30 + r.body.order) }); c = P.concerns(x, F.root); await c.shellReady; await Promise.all(c.all("shell-box").map((b) => b.shellReady));
    ok("none looked at for long: said once, at the top", [texts(c, "shell-concerns-unused").length, c.all("shell-box-unused").length, c.all("shell-box-wakes").length > 0], [1, 1, true]);
    const main = new Node("main"), nx = main.appendChild(new Node("section")); nx.className = "shell-next"; P.forget(); B.forget(); c = P.concerns(x, F.root); main.appendChild(c); await c.shellReady; await settle();
    ok("above what to do next", [main.childNodes[0].className.includes("shell-concerns-unused"), main.childNodes[1] === nx], [true, true]);
  }
  // when its source was read: an ask naming `read` says Updated, and Can't check once that read is over a day old, or unknown
  {
    const reads = (h, gap) => (F) => Object.values(F.records).forEach((r, i) => {
      if (r.body.kind === "Sowing") { if (!(gap && i % 50 === 0)) r.body.read_at = F.ago(h) }
      if (r.body.kind === "Box" && r.body.ask) r.body.ask.read = "read_at";
      if (r.body.kind === "Statement" && r.body.question) r.body.question.read = "read_at";
    });
    const once = (e) => texts(e, "shell-cant-mark").concat(texts(e, "shell-says-state")).filter((t) => t === W.box_cant).length;   // Can't check, said how many times
    let b = await boxOf("why", reads(2)), when = texts(b.e, "shell-says-when");
    ok("read two hours ago: Updated, when, and its time in UTC", when, [fill(W.box_updated, { r: fill(W.box_ago_h, { n: 2 }), t: B.clock(NOW - 2 * 36e5) })]);
    ok("and its sentences are checked", b.e.all("shell-cant").length, 0);
    // figure: one big number counted from the rows, never typed; its idea beside it; Can't check stands in for it
    const fig = (extra, rd) => (F) => { (rd || reads(2))(F); const id = F.add({ kind: "Suggestion", title: "Ask them", stage: "proposed", tool: "", inputs: { brief: "b" }, why: "w", press: "Ask all {all}", plain: "{all} beds, {sum:tries} tries." });
      Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") Object.assign(r.body, { shows: "figure", draw: Object.assign({ label: "sowings right now", value: "tries", also: "{sum:tries} tries in all", idea: id }, extra || {}) }) }) };
    b = await boxOf("now", fig());
    const n = b.e.all("shell-fig-n")[0].textContent;
    ok("figure: the count of its rows, big, its label and also, then Updated", [/^\d+$/.test(n), texts(b.e, "shell-fig-label"), /^\d+ tries in all$/.test(texts(b.e, "shell-fig-also")[0]), b.e.all("shell-fig")[0].all("shell-box-updated").length, b.e.all("h1").length + b.e.all("h2").length], [true, ["sowings right now"], true, 1, 0]);
    ok("its idea: plain and press with the same counts filled, Not now, and nothing is sent", [texts(b.e, "shell-fig-plain")[0] === n + " beds, " + texts(b.e, "shell-fig-also")[0].split(" ")[0] + " tries.", b.e.all("shell-fig-idea")[0].all("button").map((y) => y.textContent), texts(b.e, "shell-fig-note")], [true, ["Ask all " + n, W.fig_not_now], [W.fig_nothing_sent]]);
    b = await boxOf("now", fig({}, reads(27)));
    ok("figure, source too old: Can't check at its place, why under it, its press not pressable", [texts(b.e, "shell-fig-n"), texts(b.e, "shell-fig-why"), b.e.all("shell-fig-idea")[0].all("button")[0].disabled, b.e.all("shell-fig-idea")[0].all("button")[0].textContent], [[W.box_cant], [W.box_why_old], true, W.fig_cant_who]);
    // a column's own options: how long ago first with the date in grey under it, and a quiet second field under a value
    const cols = (F) => { reads(2)(F); Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") r.body.columns = [{ label: "Bed", field: "bed" }, { label: "Where", field: "sown_in", sub: "bed_id" }, { label: "When", field: "at", as: "ago" }] }) };
    b = await boxOf("now", cols);
    const row = b.e.all("shell-box-table")[0].all("tr")[1], cells = row.all("td");
    ok("as ago: “N ago” first, then its date in grey under it", [/ago$/.test(cells[2].firstChild.textContent), cells[2].all("shell-box-sub").length === 1 && /\d/.test(cells[2].all("shell-box-sub")[0].textContent)], [true, true]);
    ok("sub: the second field in grey under the value", [cells[1].all("shell-box-sub").length, cells[1].all("shell-box-sub")[0].textContent.length > 0], [1, true]);
    const plat = cells[1].firstChild.textContent;
    b = await boxOf("now", (F) => { cols(F); Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") r.body.columns[1] = { label: "Where", field: "bed", sub: "sown_in", sub_unless: "seed_tray" } }) });
    ok("sub_unless: the usual value isn't said", b.e.all("shell-box-table")[0].all("tr").slice(1).every((tr) => { const t = tr.all("td")[1].all("shell-box-sub"); return !t.length || t[0].textContent !== "Seed tray" }), true);
    // a status column: the first rule the row meets names the cell, its label with its tone's dot; none met, the missing mark
    const stat = (rules) => (F) => { cols(F); Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") r.body.columns = [{ label: "Bed", field: "bed" }, { label: "State", status: rules }] }) };
    const cell = (e) => e.all("shell-box-table")[0].all("tr")[1].all("td")[1];
    b = await boxOf("now", stat([{ label: "Old", tone: "bad", where: { at: { older_than: { hours: 10000 } } } }, { label: "Here", tone: "good", where: { at: { exists: true } } }, { label: "Also", tone: "wait", where: {} }]));
    ok("status: the first rule met, its label with its tone's class", [cell(b.e).textContent, cell(b.e).all("shell-tone-good").length, cell(b.e).all("shell-tone-bad").length], ["Here", 1, 0]);
    b = await boxOf("now", stat([{ label: "Old", tone: "bad", where: { at: { older_than: { hours: 10000 } } } }]));
    ok("status: no rule met draws the missing mark", [cell(b.e).textContent, cell(b.e).all("shell-tone").length], [x0.MISSING, 0]);
    b = await boxOf("now", stat([{ label: "Here", tone: "loud", where: { at: { exists: true } } }]));
    ok("status: a tone not known gets no tone class", [cell(b.e).textContent, cell(b.e).all("shell-tone").length, cell(b.e).all("shell-tone-loud").length], ["Here", 1, 0]);
    // a field the row holds under @ (ask.reads' @read) is a field like any other: only @kind.newest(_ok). reads facts
    const statAt = (rules) => (F) => { stat(rules)(F); Object.values(F.records).forEach((r) => { if (r.body.kind !== "Box" && r.body.kind !== "Statement") r.body["@read"] = { state: "ok" } }) };
    b = await boxOf("now", statAt([{ label: "Live", tone: "good", where: { "@read.state": "ok" } }]));
    ok("status: a rule on @read.state reads the row's own field, not facts of a kind “read”", [cell(b.e).textContent, cell(b.e).all("shell-tone-good").length], ["Live", 1]);
    b = await boxOf("getin", reads(0.5)); ok("a graph with no sentences says it under itself", texts(b.e, "shell-box-updated"), [fill(W.box_updated, { r: fill(W.box_ago_m, { n: 30 }), t: B.clock(NOW - 0.5 * 36e5) })]);
    b = await boxOf("why", reads(27)); ok("read 27 hours ago: no Updated, Can't check, and why", [texts(b.e, "shell-says-when").length, once(b.e), b.e.all("shell-cant").some((c) => c.textContent.includes(W.box_why_old))], [0, 1, true]);
    b = await boxOf("getin", reads(27)); ok("an old graph isn't drawn as now", [b.e.all("shell-box-updated").length, b.e.all("shell-cant").some((c) => c.textContent.includes(W.box_why_old))], [0, true]);
    b = await boxOf("why", reads(2, true)); ok("a row that doesn't say when it was read: Can't check, and says that", [once(b.e), b.e.all("shell-cant").filter((c) => c.textContent.includes(W.box_why_unread)).length], [1, 1]);
    b = await boxOf("tries", reads(27)); ok("an old table with sentences says why once", b.e.all("shell-cant").filter((c) => c.textContent.includes(W.box_why_old)).length, 1);
    ok("an old table says Can't check once, its rows still there, dimmed", [once(b.e), b.e.all("shell-box-dim").length, b.e.all("shell-box-dim")[0] && b.e.all("shell-box-dim")[0].textContent.length > 0], [1, 1, true]);
    b = await boxOf("why", reads(2)); ok("a box read in time is not dimmed", b.e.all("shell-box-dim").length, 0);
    // read {source}: the last run of every Automation with a step that requests that connection (run facts)
    const src = (runs, opt) => (F) => { opt = opt || {};
      Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.ask) r.body.ask.read = { kind: "SourceRead", source: "beds-src" }; if (r.body.kind === "Statement" && r.body.question) r.body.question.read = { source: "beds-src" } });
      const autos = opt.none ? [] : [F.add({ kind: "Automation", name: "a", steps: [{ action: "request", connection: "beds-src" }] })].concat(opt.two ? [F.add({ kind: "Automation", name: "b", steps: [{ action: "request", connection: "beds-src" }] })] : []);
      const other = F.add({ kind: "Automation", name: "o", steps: [{ action: "request", connection: "other" }] });
      const fs = (runs || []).map((d) => ({ id: autos[d.a || 0], at: F.ago(d.h), body: Object.assign({ kind: "run", state: "done", ok: true, ended: F.ago(d.h) }, d.b || {}) })).concat([{ id: other, at: F.ago(0.1), body: { kind: "run", state: "done", ok: true, ended: F.ago(0.1) } }]);
      const f0 = F.brain.factsOf; F.brain.factsOf = async (ids, kinds) => kinds.indexOf("run") >= 0 ? JSON.parse(JSON.stringify(fs.filter((f) => ids.indexOf(f.id) >= 0))) : f0(ids, kinds) };
    const upd = (h) => [fill(W.box_updated, { r: fill(W.box_ago_h, { n: h }), t: B.clock(NOW - h * 36e5) })];
    b = await boxOf("why", src([{ h: 30 }, { h: 3 }])); ok("read {source}: its automation's newest run, never another source's", texts(b.e, "shell-says-when"), upd(3));
    b = await boxOf("why", src([{ h: 27 }])); ok("its last run over a day old: Can't check", [texts(b.e, "shell-says-when").length, once(b.e)], [0, 1]);
    b = await boxOf("why", src([{ h: 1, b: { ok: false, state: "failed", error: "users.list: the service answered 502" } }]));
    ok("its last run not ok: Can't check, the error on hover", [once(b.e), b.e.all("shell-cant").some((c) => c.attrs && c.attrs.title === "users.list: the service answered 502")], [1, true]);
    b = await boxOf("why", src([{ h: 1 }, { h: 2, a: 1, b: { ok: false, state: "failed", error: "x" } }], { two: true })); ok("two automations behind it, one not ok: Can't check", once(b.e), 1);
    b = await boxOf("why", src([{ h: 1 }, { h: 5, a: 1 }], { two: true })); ok("two automations, both ok: as fresh as the older last run", texts(b.e, "shell-says-when"), upd(5));
    b = await boxOf("why", src([{ h: 2, b: { ok: undefined, ended: undefined } }])); ok("a run filed with no ok: done stands for ok, at for ended", texts(b.e, "shell-says-when"), upd(2));
    b = await boxOf("why", src([])); ok("its automation never ran: Can't check", once(b.e), 1);
    b = await boxOf("why", src([{ h: 4, a: 1 }], { two: true })); ok("one never ran, one ran ok: still Can't check", once(b.e), 1);
    b = await boxOf("why", src([{ h: 1, b: { ok: false, state: "refused", error: "run_as may not" } }, { h: 2, a: 1 }], { two: true }));
    ok("one refused, one ok: Can't check, the refusal on hover", [once(b.e), b.e.all("shell-cant").some((c) => c.attrs && c.attrs.title === "run_as may not")], [1, true]);
    b = await boxOf("why", src([{ h: 1, b: { ok: undefined, state: "refused" } }])); ok("a refused run with no ok blocks too", once(b.e), 1);
    { b = await boxOf("why", (F) => { src([{ h: 3 }])(F); const f0 = F.brain.find; F.brain.find = async (a) => a.kind === "Automation" ? { results: [], cursor: String(+(a.cursor || 0) + 1) } : f0(a) });
      ok("more automations than it looks through: Can't check, never a partial answer", once(b.e), 1); }
    { let seen = 0; b = await boxOf("why", (F) => { src([{ h: 3 }])(F); const f0 = F.brain.find; F.brain.find = async (a) => { if (a.kind !== "Automation") return f0(a); const all = await f0(Object.assign({}, a, { cursor: undefined }));
        const n = +(a.cursor || 0); seen++; return n < 5 ? { results: [], cursor: String(n + 1) } : { results: all.results, cursor: null } } });
      ok("pages until the cursor ends: an automation on the sixth page counts", [texts(b.e, "shell-says-when"), seen], [upd(3), 6]); }
    b = await boxOf("why", src([], { none: true })); ok("no automation requests that source: Can't check", once(b.e), 1);
    b = await boxOf("why"); ok("an ask without read: as before, Checked now", texts(b.e, "shell-says-when"), [fill(W.box_checked, { t: b.x.time(NOW) })]);
  }
  { // a box holds shapes in order: one ask, each shape a part, Updated said once
    const W = WORDS.sentences || WORDS.SENTENCES, set = (o) => (F) => { Object.values(F.records).forEach((r) => { if (r.body.kind === "Statement" && r.body.question) r.body.question.read = "read_at"; if (r.body.kind === "Sowing") r.body.read_at = F.ago(2); if (r.body.kind === "Box" && r.body.ask) r.body.ask.read = "read_at"; if (r.body.kind === "Box" && r.body.name === "Right now") Object.assign(r.body, o) }) };
    const tri = { sub: "sown_in", value: "tries", status: "outcome", when: "at", press: "Ask {n}" };
    let b = await boxOf("now", set({ shows: ["figure", "balance", "triage"], draw: { figure: { label: "sowings right now" }, balance: { left: { label: "Rotted", where: { outcome: "rotted" } }, right: { label: "Came up", where: { outcome: "in" } } }, triage: tri } }));
    const parts = b.e.all("shell-box-part").map((p) => p.className.split(" ").pop());
    ok("three shapes: three parts, in the order given", parts, ["shell-box-part-figure", "shell-box-part-balance", "shell-box-part-triage"]);
    const rows = b.e.all("shell-triage-row").length, n = +b.e.all("shell-fig-n")[0].textContent;
    ok("each part reads the one ask: the figure counts what the triage lists", [rows === Math.min(n, 8), b.e.all("shell-balance-v").length], [true, 2]);
    ok("balance: two counts of the box's own rows, each its label, never more than the figure", [texts(b.e, "shell-balance-k"), texts(b.e, "shell-balance-v").map(Number).every((v) => v >= 0 && v <= n)], [["Rotted", "Came up"], true]);
    ok("Updated is said once a box, never under the figure in the middle", [b.e.all("shell-box-updated").length, b.e.all("shell-fig")[0].all("shell-box-updated").length], [1, 0]);
    const go = b.e.all("shell-triage-act")[0].all("shell-ref-move-main")[0];
    ok("triage: nothing picked, its press says 0 and can't be pressed", [go.textContent, go.disabled], ["Ask 0", true]);
    b.e.all("shell-triage-all")[0].click();
    const go2 = b.e.all("shell-triage-act")[0].all("shell-ref-move-main")[0];
    ok("Select all picks every row, and the press counts them", [go2.textContent, go2.disabled, b.e.all("shell-triage-on").length], ["Ask " + n, false, Math.min(n, 8)]);
    ok("triage: every row picked, Select all can't be pressed", b.e.all("shell-triage-all")[0].disabled, true);
    ok("triage: Show all, when there is more, opens the action row and is nowhere else", [b.e.all("shell-triage-act")[0].all("shell-box-all").length, b.e.all("shell-box-all").length], n > 8 ? [1, 1] : [0, 0]);
    b = await boxOf("now", set({ shows: ["figure", "cards"], draw: { cards: { sub: "sown_in", value: "tries", unit: "tries" } } }));
    ok("figure · cards: a card a record, six at most, then Show all", [b.e.all("shell-card").length <= 6, b.e.all("shell-card").length > 0, b.e.all("shell-box-updated").length], [true, true, 1]);
    b = await boxOf("now", (F) => { set({ shows: ["figure", "triage"], draw: { triage: tri } })(F); Object.values(F.records).forEach((r) => { if (r.body.kind === "Sowing") r.body.read_at = F.ago(27) }) });
    ok("a figure first, its source too old: Can't check said once, at the figure's place", b.e.all("shell-cant").length + b.e.all("shell-fig-cant").length, 1);
    ok("triage's second line: a stored word reads as one (seed_tray, Seed tray)", b.e.all("shell-triage-row").map((r) => r.all("shell-box-sub")[0].textContent).every((t) => t.indexOf("_") < 0), true);
    b = await boxOf("now", set({ shows: "triage", draw: tri }));
    ok("one word is a list of one, and a flat draw is that shape's", [b.e.all("shell-box-part").length, b.e.all("shell-triage-act")[0].all("shell-ref-move-main")[0].textContent], [1, "Ask 0"]);
    b = await boxOf("now", set({ shows: ["balance"], draw: { balance: { left: { label: "Rotted" } } } }));
    ok("a balance without both sides: Can't check, never half drawn", [b.e.all("shell-balance").length, b.e.all("shell-cant").length > 0], [0, true]);
    b = await boxOf("now", set({ shows: ["nonsense"] }));
    ok("no shape it knows: Can't check", b.e.all("shell-cant").length > 0, true);
    b = await boxOf("now", set({ shows: ["figure", 7, "a b"] }));
    ok("a number or a spaced word: a Can't check part each, with one class and the word only in data-shape", [b.e.all("shell-box-part").map((p) => p.className), b.e.all("shell-box-part")[2].attrs["data-shape"]], [["shell-box-part shell-box-part-figure", "shell-box-part", "shell-box-part"], "a b"]);
    b = await boxOf("now", set({ shows: ["figure", "nonsense", "cards"], draw: { cards: { value: "tries" } } }));
    ok("a word it doesn't know: that part says Can't check, the others still draw", [b.e.all("shell-box-part").length, b.e.all("shell-box-part")[1].all("shell-cant").length, b.e.all("shell-fig-n").length, b.e.all("shell-card").length > 0], [3, 1, 1, true]);
    // funnel: stages in order, each count, the drop between, amber where most drop out; People or %
    const fun = { stages: [{ label: "Sown" }, { label: "Tried twice", where: { tries: { ge: 2 } } }, { label: "Tried three times", where: { tries: { ge: 3 } } }, { label: "Came up", where: { outcome: "in" } }],
                  drops: [{ label: "tried once", press: "Ask them" }, { label: "stopped at two" }, { label: "never came up" }] };
    b = await boxOf("now", set({ shows: ["figure", "funnel"], draw: { funnel: fun } }));
    const fn = texts(b.e, "shell-funnel-n").map((t) => +t.replace(/,/g, "")), figN = +b.e.all("shell-fig-n")[0].textContent.replace(/,/g, "");
    ok("funnel: a step a stage, in order, the first every row (what the figure counts)", [texts(b.e, "shell-funnel-k"), fn[0]], [["Sown", "Tried twice", "Tried three times", "Came up"], figN]);
    ok("funnel: each stage keeps only who reached the one before (never more)", fn.every((v, i) => i === 0 || v <= fn[i - 1]), true);
    const dr = texts(b.e, "shell-funnel-drop").map((t) => t.replace("Ask them", ""));
    ok("funnel: each gap says how many dropped, in its words", dr, [(fn[0] - fn[1]) + " tried once", (fn[1] - fn[2]) + " stopped at two", (fn[2] - fn[3]) + " never came up"].map((t) => t.replace(/^(\d+)/, (m) => (+m).toLocaleString("en"))));
    const lose = [0, 1, 2].map((i) => fn[i] ? (fn[i] - fn[i + 1]) / fn[i] : 0), worst = lose.indexOf(Math.max(...lose));
    ok("funnel: amber on the one gap that loses the largest share", b.e.all("shell-funnel-drop").map((d) => /shell-funnel-amber/.test(d.className)), [0, 1, 2].map((i) => i === worst && lose[i] > 0));
    ok("funnel: a drop's press is a button beside it (it tells the page only); one without press has none", b.e.all("shell-funnel-drop").map((d) => d.all("shell-ref-move").length), [1, 0, 0]);
    ok("funnel: each stage's count and each drop's count open the records they counted", [b.e.all("shell-funnel-n").every((n) => n.all("shell-num-press").length === 1), b.e.all("shell-funnel-drop").every((d) => d.all("shell-num-press").length === 1)], [true, true]);
    { const dp = b.e.all("shell-funnel-drop")[0].all("shell-num-press")[0], dn = Number(dp.textContent.replace(/,/g, "")); dp.click(); await settle();
      ok("funnel: a drop pressed lists those who reached the stage and not the next", b.e.all("shell-behind-row").length, Math.min(dn, 24)); }
    b.e.all("shell-funnel-as")[0].all("button")[1].click();
    const pc = texts(b.e, "shell-funnel-n");
    ok("funnel: % shows each stage as a share of the first", [pc[0], pc.every((t) => /^\d+%$/.test(t))], ["100%", true]);
    {   // hours: the funnel counts only the newest hours of its rows, and compares with the hours before them, from one read
      const reads = [];
      b = await boxOf("now", (F, x) => { set({ shows: ["funnel"], ask: { kind: "Sowing", time: "at", hours: 6 }, draw: { funnel: Object.assign({ compare: "before", hours: 3 }, fun) } })(F, x); const f0 = F.brain.find; F.brain.find = (a) => { reads.push(a); return f0(a) } });
      const runs = Object.values(b.F.records).filter((y) => y.body.kind === "Sowing").map((y) => Date.parse(y.body.at));
      const inNow = runs.filter((t) => t > NOW - 3 * 36e5).length, inWas = runs.filter((t) => t <= NOW - 3 * 36e5 && t > NOW - 6 * 36e5).length;
      ok("funnel hours: the first stage counts the newest hours only", +texts(b.e, "shell-funnel-n")[0].replace(/,/g, ""), inNow);
      ok("funnel hours: the window before comes from the same read", [inNow > 0 && inWas > 0, texts(b.e, "shell-funnel-was")[0].replace(/[^0-9]/g, ""), reads.length], [true, String(inWas), 1]);
    }
    b = await boxOf("now", set({ shows: ["funnel"], draw: { funnel: Object.assign({ compare: "before" }, fun) } }));
    ok("funnel: compare reads the window before and says it under each count", b.e.all("shell-funnel-was").length === 4 && texts(b.e, "shell-funnel-was").every((t) => / before$/.test(t)), true);
    b = await boxOf("now", set({ shows: ["funnel"], draw: { funnel: { stages: [{ label: "Sown" }, { label: "Came up", where: { outcome: "in" } }, { label: "Came back", missing: "no source yet" }], drops: [{ label: "never came up" }, { label: "x" }] } } }));
    { const b2 = await boxOf("now", set({ shows: ["funnel"], draw: { funnel: { stages: [{ label: "Came back", missing: "no source" }, { label: "Sown" }, { label: "Came up", where: { outcome: "in" } }] } } }));
      b2.e.all("shell-funnel-as")[0].all("button")[1].click();
      ok("funnel: a first stage with no source: % are of the next stage it counts", texts(b2.e, "shell-funnel-n")[0], "100%"); }
    ok("funnel: a stage with no source yet says Can't check and why, no number, no drop into it", [b.e.all("shell-funnel-n").length, b.e.all("shell-funnel-drop").length, texts(b.e, "shell-funnel-cant")], [2, 1, [W.box_cant + " \u00b7 no source yet"]]);
    b = await boxOf("now", set({ shows: ["funnel"], draw: { funnel: { stages: [{ label: "Only one" }] } } }));
    ok("funnel: under two stages, or a stage with no label: Can't check, never half drawn", [b.e.all("shell-funnel").length, b.e.all("shell-cant").length > 0], [0, true]);
    b = await boxOf("now", set({ shows: ["funnel"], draw: { funnel: { stages: [{ label: "A" }, { where: { tries: { ge: 2 } } }] } } }));
    ok("funnel: a stage with no label is not dropped quietly", b.e.all("shell-funnel").length, 0);
    void W;
  }
  { // paths: a row field may be a.b.c, or steps[*].c over a list's items (drawn: the first set; matched: any item)
    const rp = (o) => ({ id: "p", body: o });
    ok("pick: a dotted path walks objects; a plain name as before", [S.pick({ trigger: { every: 3 } }, "trigger.every"), S.pick({ a: 1 }, "a"), S.pick({ "a.b": 2, a: { b: 3 } }, "a.b"), S.pick({ a: 1 }, "b")], [3, 1, 2, undefined]);
    ok("pick: [*] draws the first item that has it", S.pick({ steps: [{}, { c: "" }, { c: "mail" }, { c: "chat" }] }, "steps[*].c"), "mail");
    ok("groups: by a dotted path", B.groups([rp({ t: { every: 1 } }), rp({ t: { every: 2 } }), rp({ t: { every: 2 } })], { by: "t.every" }).map((g) => [g.key, g.rows.length]), [["2", 2], ["1", 1]]);
    ok("meets: a dotted key and a range", [S.meets({ trigger: { every: 5 } }, { "trigger.every": { gt: 0 } }), S.meets({ trigger: { every: 0 } }, { "trigger.every": { gt: 0 } })], [true, false]);
    ok("meets: [*] holds when any item does; none, as a field not set", [S.meets({ steps: [{ c: "a" }, { c: "b" }] }, { "steps[*].c": "b" }), S.meets({ steps: [{ c: "a" }] }, { "steps[*].c": "b" }), S.meets({ steps: [] }, { "steps[*].c": { exists: false } })], [true, false, true]);
    const rows2 = [rp({ s: [{ c: "a" }, { c: "b" }] }), rp({ s: [{ c: "b" }] })], box2 = { split: "s[*].c" };
    ok("a split's value through [*] matches any item", B.parts(rows2, box2, B.scale(rows2, box2, [])).map((p) => [p.v.key, p.n]), [["a", 1], ["b", 2]]);
  }
  { // a status rule may read a row's facts (@kind.newest_ok.field) against the row's own schedule (older_than its path): live, stale, never
    const rules = [{ label: "Never", tone: "off", where: { "@ran.newest_ok.ended": { exists: false } } },
      { label: "Stale", tone: "bad", where: { "@ran.newest_ok.ended": { older_than: { field: "trigger.every", times: 1, plus: 1 } } } },
      { label: "Live", tone: "good", where: { "@ran.newest_ok.ended": { exists: true } } }];
    let ids = [];
    const sb = await boxOf("now", (F) => {
      const runs = Object.values(F.records).filter((y) => y.body.kind === "Sowing").sort((p, q) => (p.body.at < q.body.at ? 1 : -1));
      ids = [runs[0].id, runs[1].id, runs[2].id]; runs.forEach((y) => { y.body.trigger = { every: 3600 } });   // every hour, an hour's grace
      Object.values(F.records).forEach((y) => { if (y.body.kind === "Box" && y.body.name === "Right now") y.body.columns = [{ label: "Bed", field: "bed" }, { label: "State", status: rules }] });
      F.facts.push({ id: ids[0], at: F.ago(0.5), body: { kind: "ran", ended: F.ago(0.5), ok: true } });
      F.facts.push({ id: ids[1], at: F.ago(3), body: { kind: "ran", ended: F.ago(3), ok: true } });
      F.facts.push({ id: ids[2], at: F.ago(0.2), body: { kind: "ran", ended: F.ago(0.2), ok: false } });
    });
    sb.e.all("shell-box-all").forEach((b) => b.click());
    const state = (id) => { const tr = sb.e.all("tbody")[0].childNodes.find((t) => t.childNodes[0].all("a").some((a) => a.getAttribute("href") === "#" + id)); return tr && tr.childNodes[1].textContent };
    ok("status over facts: a good run within its schedule is live, an old one stale, only failed runs never", ids.map(state), ["Live", "Stale", "Never"]);
  }
  { // a fact whose body has no time: a rule reads the fact's own write time as at
    let ids = [];
    const mb = await boxOf("now", (F) => {
      const runs = Object.values(F.records).filter((y) => y.body.kind === "Sowing").sort((p, q) => (p.body.at < q.body.at ? 1 : -1));
      ids = [runs[0].id, runs[1].id];
      Object.values(F.records).forEach((y) => { if (y.body.kind === "Box" && y.body.name === "Right now") y.body.columns = [{ label: "Bed", field: "bed" }, { label: "State", status: [{ label: "Stuck", tone: "bad", where: { "@moved.newest.at": { older_than: { hours: 1 } } } }, { label: "Moving", tone: "good", where: { "@moved.newest.at": { exists: true } } }] }] });
      F.facts.push({ id: ids[0], at: F.ago(3), body: { kind: "moved", move: "claim", to: "claimed" } });
      F.facts.push({ id: ids[1], at: F.ago(0.2), body: { kind: "moved", move: "claim", to: "claimed" } });
    });
    mb.e.all("shell-box-all").forEach((b) => b.click());
    const state = (id) => { const tr = mb.e.all("tbody")[0].childNodes.find((t) => t.childNodes[0].all("a").some((a) => a.getAttribute("href") === "#" + id)); return tr && tr.childNodes[1].textContent };
    ok("a fact with no time in its body: its own write time", ids.map(state), ["Stuck", "Moving"]);
  }
  { // a gap card where a box would be, a quiet source said on top, and every number opening the records it counted
    const setBox = (f) => (F) => Object.values(F.records).forEach((r) => { if (r.body.kind === "Box" && r.body.name === "Right now") f(r.body) });
    let g = await boxOf("now", setBox((b) => { b.ask = Object.assign({}, b.ask, { read: { source: "src0" } }); b.ask.kind = "Letter" }));
    ok("gap: no rows and no reader for its source: Needs src0, No reader, and what fixes it, instead of the box",
      [texts(g.e, "shell-gap-need")[0], g.e.all("shell-tone-off").length, texts(g.e, "shell-gap-fix")[0] === W.box_gap_fix_none, g.e.all("shell-box-body").length],
      [fill(W.box_gap_needs, { what: "src0" }) + W.box_gap_none, 1, true, 0]);
    g = await boxOf("now", setBox((b) => { b.ask = Object.assign({}, b.ask, { kind: "Letter" }); b.gap = { fix: "Connect the source.", press: "Open Connections" } }));
    ok("gap: no rows and no record of its kind: None yet, with the box's own fix and press", [texts(g.e, "shell-gap-need")[0], texts(g.e, "shell-gap-fix")[0], texts(g.e, "shell-ref-move-main")[0]],
      [fill(W.box_gap_needs, { what: "Letter" }) + W.box_gap_empty, "Connect the source.", "Open Connections"]);
    g = await boxOf("now", (F) => {
      setBox((b) => { b.ask = Object.assign({}, b.ask, { read: { source: "src1" } }) })(F);
      const a = F.add({ kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "src1" }] });
      F.facts.push({ id: a, at: F.ago(10), body: { kind: "run", ended: F.ago(10), ok: true, writes: 5 } });
    });
    ok("quiet: rows, but its source stopped reading: said once on top, the rows dimmed, no gap card",
      [g.e.all("shell-quiet").length, g.e.all("shell-tone-wait").length > 0, g.e.all("shell-box-dim").length, g.e.all("shell-gap").length, texts(g.e, "shell-quiet")[0].indexOf(fill(W.box_quiet, { what: "src1" })) >= 0],
      [1, true, 1, 0, true]);
    g = await boxOf("now", (F) => {
      setBox((b) => { b.ask = Object.assign({}, b.ask, { read: { source: "src1" } }) })(F);
      const a = F.add({ kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "src1" }] });
      F.facts.push({ id: a, at: F.ago(0.2), body: { kind: "run", ended: F.ago(0.2), ok: true, writes: 5 } });
    });
    ok("a fresh source: the box as it was, no gap and no quiet line", [g.e.all("shell-quiet").length, g.e.all("shell-gap").length, g.e.all("shell-box-table").length], [0, 0, 1]);
    // a number opens the records it counted: a grouped table's count cell
    g = await boxOf("now", setBox((b) => { b.by = "sown_in"; b.columns = [] }));
    const n0 = g.e.all("shell-num-press")[0], want = Number(n0.textContent.replace(/,/g, ""));
    ok("a number is a press, closed at first", [!!n0, n0.getAttribute("aria-expanded"), g.e.all("shell-behind").length], [true, "false", 0]);
    n0.click(); await settle();
    const n1 = g.e.all("shell-num-press")[0];
    ok("pressed: the records it counted open under the box, each a link, as many as the number",
      [n1.getAttribute("aria-expanded"), g.e.all("shell-behind").length, g.e.all("shell-behind-row").length], ["true", 1, Math.min(want, 24)]);
    n1.click(); await settle();
    ok("pressed again: closed", g.e.all("shell-behind").length, 0);
    { // one look through a source's readers for every box that names it, within a refresh tick
      let looks = 0;
      const { F, x } = start();
      setBox((b) => { b.ask = Object.assign({}, b.ask, { read: { source: "src1" } }) })(F);
      const a = F.add({ kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "src1" }] });
      F.facts.push({ id: a, at: F.ago(0.2), body: { kind: "run", ended: F.ago(0.2), ok: true, writes: 5 } });
      const f0 = F.brain.find; F.brain.find = async (q) => { if (q.kind === "Automation") looks++; return f0(q) };
      const e1 = B.box(x, F.ids.now); await e1.shellReady; const e2 = B.box(x, F.ids.now); await e2.shellReady;
      ok("the source is looked through once for both boxes, and no second lastRead beside it", looks, 1);
    }
    { // a part that throws leaves no press behind it; two numbers with one label open their own rows
      g = await boxOf("now", setBox((b) => { b.by = "sown_in"; b.columns = [{ label: "N", count: {} }, { label: "N", count: { outcome: "in" } }] }));
      const ps = g.e.all("shell-num-press"), a0 = Number(ps[0].textContent.replace(/,/g, "")), b0 = ps[1].textContent;
      ps[1].click(); await settle();
      ok("two numbers with one label: the second opens its own rows", g.e.all("shell-behind-row").length, Math.min(Number(String(b0).split(" ")[0].replace(/,/g, "")), 24));
    }
  }
  { // ask.reads: each row carries how its source's readers fared ("@read"), and rules and counts read it as a field
    const NOW = Date.now(), iso = (h) => new Date(NOW - h * 3600e3).toISOString();
    const autos = [{ id: "a1", body: { kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "ok-src" }] } },
      { id: "a2", body: { kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "bad-src" }] } },
      { id: "a3", body: { kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "new-src" }] } }];
    const facts = [{ id: "a1", at: iso(0.5), body: { kind: "run", ended: iso(0.5), ok: true, writes: 12 } }, { id: "a2", at: iso(0.2), body: { kind: "run", ended: iso(0.2), ok: false, error: "refused" } }];
    let looks = 0;
    const brain = { find: async (a) => { if (a.kind === "Automation") looks++; return { results: a.kind === "Automation" ? autos : [] } }, factsOf: async (ids) => facts.filter((f) => ids.includes(f.id)) };
    const rows = ["ok-src", "bad-src", "new-src", "lone-src"].map((n, i) => ({ id: "c" + i, body: { kind: "Connection", name: n } }));
    const r = await B.withReads(brain, { kind: "Connection", reads: "name" }, Promise.resolve({ rows: rows }));
    ok("ask.reads: ok, failed with its reason, never, none", r.rows.map((w) => [w.body["@read"].state, w.body["@read"].error || null]), [["ok", null], ["failed", "refused"], ["never", null], ["none", null]]);
    ok("ask.reads: the time and rows of a good read", [typeof r.rows[0].body["@read"].at, r.rows[0].body["@read"].rows], ["string", 12]);
    ok("ask.reads: the readers are looked through once for all the rows", looks, 1);
    ok("ask.reads: a count reads it as a field", r.rows.filter((w) => S.meets(w.body, { "@read.state": "ok" })).length, 1);
    { // a source pushed by its hook (no reader): its newest hook fact is its last read; a hook that never sent one is never read
      const conns = [{ id: "h1", body: { kind: "Connection", name: "push-src", hook: "hk_1" } }, { id: "h2", body: { kind: "Connection", name: "mute-src", hook: "hk_2" } }, { id: "h3", body: { kind: "Connection", name: "lone-src" } }, { id: "h4", body: { kind: "Connection", name: "block-src", hook: { path: "/hooks/x", signature: "hmac", keep: 30 } } }, { id: "h5", body: { kind: "Connection", name: "empty-src", hook: {} } }];
      const hooks = [{ id: "h1", at: iso(0.1), body: { kind: "hook", connection: "push-src" } }, { id: "h4", at: iso(0.2), body: { kind: "hook", connection: "block-src" } }];
      let lim = null;
      const hb = { find: async (a) => ({ results: a.kind === "Automation" ? autos : a.kind === "Connection" ? conns.filter((c) => a.where.any.some((w) => w.value === c.body.name)) : [] }),
        factsOf: async (ids, kinds, n) => { if (kinds.includes("hook")) lim = n; return facts.concat(hooks).filter((f) => ids.includes(f.id) && kinds.includes(f.body.kind || "run")) } };
      const rs = ["ok-src", "push-src", "mute-src", "lone-src", "block-src", "empty-src"].map((n, i) => ({ id: "p" + i, body: { kind: "Connection", name: n } }));
      const hr = await B.withReads(hb, { kind: "Connection", reads: "name" }, Promise.resolve({ rows: rs }));
      ok("ask.reads: a hook-fed source is read when its newest hook fact came; one never sent is never; no hook, no reader: none; a hook declared as a block counts, an empty one does not",
        hr.rows.map((w) => w.body["@read"].state), ["ok", "ok", "never", "none", "ok", "none"]);
      ok("ask.reads: the hook's time is its last read, asked for the newest fact alone", [typeof hr.rows[1].body["@read"].at, lim], ["string", 1]);
    }
    const none = await B.withReads(brain, { kind: "Connection" }, Promise.resolve({ rows: rows }));
    ok("no ask.reads: rows as they were", "@read" in none.rows[0].body, false);
  }
  { // a fact column: each row's newest fact of a kind, read once for every row the box read; open: a cell that opens a record
    const calls = [], cols = [{ label: "Bed", field: "bed" }, { label: "Last", fact: "ran", pick: "newest", field: "result.word" },
      { label: "Last good", fact: "ran", pick: "newest_ok", field: "result.word", open_field: "run" }, { label: "Where", field: "sown_in", open: "acct.id" }];
    let A, Bid;
    const fb = await boxOf("now", (F) => {
      const runs = Object.values(F.records).filter((y) => y.body.kind === "Sowing").sort((p, q) => (p.body.at < q.body.at ? 1 : -1));
      A = runs[0].id; Bid = runs[1].id; runs[0].body.acct = { id: F.root };
      Object.values(F.records).forEach((y) => { if (y.body.kind === "Box" && y.body.name === "Right now") y.body.columns = cols });
      F.facts.push({ id: A, at: F.ago(5), body: { kind: "ran", ended: F.ago(5), ok: true, result: { word: "all fine" }, run: F.root } });
      F.facts.push({ id: A, at: F.ago(1), body: { kind: "ran", ended: F.ago(1), ok: false, result: { word: "it broke" }, run: A } });
      F.facts.push({ id: A, at: F.ago(0.5), body: { kind: "other", result: { word: "not this kind" } } });
      const f0 = F.brain.factsOf; F.brain.factsOf = (ids, kinds) => { if (kinds.includes("ran")) calls.push(ids.length); return f0(ids, kinds) };
    });
    const line = (id) => fb.e.all("tbody")[0].childNodes.find((tr) => tr.childNodes[0].all("a").some((a) => a.getAttribute("href") === "#" + id));
    const la = line(A), lb = line(Bid);
    ok("a fact column: the newest fact's field, of its own kind", la.childNodes[1].textContent, "it broke");
    ok("newest_ok: a newer failed run is skipped; open_field opens the id the fact holds", [la.childNodes[2].textContent, la.childNodes[2].all("a")[0].getAttribute("href")], ["all fine", "#" + fb.F.root]);
    ok("a row with no such fact: the missing mark, never a made-up value", [lb.childNodes[1].textContent, lb.childNodes[2].textContent], [fb.x.MISSING, fb.x.MISSING]);
    ok("open: a cell opens the id its row holds at that path; a row without one is plain", [la.childNodes[3].all("a")[0].getAttribute("href"), lb.childNodes[3].all("a").length], ["#" + fb.F.root, 0]);
    fb.e.all("shell-box-all")[0].click();
    ok("facts are read once, for all the rows, not again on a repaint", calls.length, 1);
    const many = [];
    const fm = await boxOf("now", (F) => {
      Object.values(F.records).forEach((y) => { if (y.body.kind === "Box" && y.body.name === "Right now") Object.assign(y.body, { columns: cols, ask: { kind: "Sowing", time: "at", hours: 720 } }) });
      const f0 = F.brain.factsOf; F.brain.factsOf = (i2, kinds) => { if (kinds.includes("ran")) many.push(i2.length); return f0(i2, kinds) };
    });
    const read = Object.values(fm.F.records).filter((y) => y.body.kind === "Sowing" && Date.parse(y.body.at) >= NOW - 720 * 36e5).length;
    ok("many rows: read in parts of at most 50, at once, each row once", [many.length, many.every((n) => n <= 50), many.reduce((p, q) => p + q, 0)], [Math.ceil(read / 50), true, read]);
    const fx = await boxOf("now", (F) => { Object.values(F.records).forEach((y) => { if (y.body.kind === "Box" && y.body.name === "Right now") y.body.columns = cols }); F.brain.factsOf = async () => { throw new Error("403") } });
    ok("facts that can't be read: Can't check in the cell, never the missing mark", fx.e.all("tbody")[0].childNodes[0].childNodes[1].textContent, fx.x.W.box_cant);
  }
  { // the page is drawn again while a named box still reads: the second drawing paints too, never left on its placeholder
    const { F, x } = start(), e1 = B.box(x, F.ids.why, { name: "Why" }), e2 = B.box(x, F.ids.why, { name: "Why" });
    await e1.shellReady; await e2.shellReady;
    ok("a box drawn twice while it reads: both paint", [e1.all("shell-box-wait").length, e2.all("shell-box-wait").length, e2.all("shell-box-name").length > 0], [0, 0, true]); }
  console.log(bad ? "pages FAILED " + bad : "pages all ok"); process.exit(bad ? 1 : 0);
})();
