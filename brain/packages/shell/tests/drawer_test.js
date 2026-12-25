/* node brain/packages/shell/tests/drawer_test.js · the Drawer and the Transcript: a Table row's press opens a Drawer with that row;
 * its pick reads go through a Connection's call bound to the row's record; the Transcript draws the lines in speaker turns with
 * the recording's player bound to them. Checked and drawn against the compiled Shell contract, in a small DOM that refuses markup. */
const path = require("path");
const { execFileSync } = require("child_process");
const { LABELS, WORDS } = require("./compiled.js");
const { check, draw, watch } = require("../ui/compose.js"), MISSING = WORDS.missing;

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const OPEN = path.resolve(__dirname, "../../../installer");
const CONTRACT = JSON.parse(execFileSync("python3", ["-c", [
  "import sys, json; sys.path.insert(0, 'pkg/tests')",
  "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk",
  "from pkg.compiler import compile_package",
  "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode() if isinstance(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'], bytes) else compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'])"].join("\n")], { cwd: OPEN }));

// a DOM with only what compose.js may use: no innerHTML, no markup
function Node(tag) { this.tagName = tag; this.className = ""; this.childNodes = []; this.parentNode = null; this._text = ""; this.on = {} }
Object.defineProperty(Node.prototype, "firstChild", { get: function () { return this.childNodes[0] || null } });
Object.defineProperty(Node.prototype, "textContent", {
  get: function () { return this._text + this.childNodes.map(function (c) { return c.textContent }).join("") },
  set: function (v) { this.childNodes = []; this._text = String(v) } });
Object.defineProperty(Node.prototype, "innerHTML", { get: function () { throw new Error("innerHTML read") }, set: function () { throw new Error("innerHTML set") } });
Node.prototype.setAttribute = function (k, v) { (this.attrs = this.attrs || {})[k] = String(v) };
Node.prototype.getAttribute = function (k) { return this.attrs && k in this.attrs ? this.attrs[k] : null };
Node.prototype.removeAttribute = function (k) { if (this.attrs) delete this.attrs[k] };
Node.prototype.addEventListener = function (type, fn) { (this.on[type] = this.on[type] || []).push(fn) };
Node.prototype.fire = function (type, e) { (this.on[type] || []).forEach(function (f) { f(e || { target: null, preventDefault: function () {} }) }) };
Node.prototype.click = function () { this.fire("click") };
Node.prototype.appendChild = function (c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c };
Node.prototype.removeChild = function (c) { this.childNodes.splice(this.childNodes.indexOf(c), 1); c.parentNode = null; return c };
Node.prototype.focus = function () {};
if (!Node.prototype.querySelector) Node.prototype.querySelector = function (sel) { var cls = String(sel).split(",").map(function (x) { return x.trim().replace(/^\./, "") }), hit = null; (function w(n) { (n.childNodes || []).forEach(function (c) { if (hit) return; if ((c.className || "").split(" ").some(function (k) { return cls.indexOf(k) >= 0 })) hit = c; else w(c) }) })(this); return hit };   // class selectors only, as the dock's empty check asks
if (!Node.prototype.insertBefore) Node.prototype.insertBefore = function (c, ref) { var i = this.childNodes.indexOf(ref); if (c.parentNode && c.parentNode.childNodes) { var j = c.parentNode.childNodes.indexOf(c); if (j >= 0) c.parentNode.childNodes.splice(j, 1) } c.parentNode = this; if (i < 0) this.childNodes.push(c); else this.childNodes.splice(this.childNodes.indexOf(ref), 0, c); return c };
if (!("children" in Node.prototype)) Object.defineProperty(Node.prototype, "children", { get: function () { return this.childNodes } });   // tabs read a pane's children
Node.prototype.all = function (cls) { var out = []; (function walk(n) { n.childNodes.forEach(function (c) {
  if (c.tagName === cls || c.className.split(" ").indexOf(cls) >= 0) out.push(c); walk(c) }) })(this); return out };
const keys = [], leaves = [];
const doc = { createElement: function (t) { return new Node(t) }, createElementNS: function (ns, t) { return new Node(t) }, body: new Node("body"),
  addEventListener: function (t, f) { if (t === "keydown") keys.push(f); if (t === "shell-leave") leaves.push(f) },
  removeEventListener: function (t, f) { var l = t === "shell-leave" ? leaves : keys, i = l.indexOf(f); if (i >= 0) l.splice(i, 1) } };
function settle() { return new Promise(function (r) { setTimeout(r, 0) }) }

// the page a package writes: an account's calls as a Table; a row opens the Drawer with that call's Transcript
const M1 = "11111111-1111-4111-8111-111111111111", M2 = "22222222-2222-4222-8222-222222222222", ACC = "33333333-3333-4333-8333-333333333333";
const PAGE = {
  v: "composition.v1",
  reads: {
    it: { call: "read", args: { key: { subject: true } } },
    lines: { call: "connection", pick: "call", args: { connection: "vexa-meetings", call: "transcript.by_id", node: { row: "/key" } },
             each: { of: "/segments", shape: { who: "/speaker", start: "/start", end: "/end", text: "/text" } } },
  },
  page: { c: "frame", p: { title: { read: "it", of: "/name" } }, kids: [
    { c: "table", p: { columns: [{ key: "title", label: "Call", as: "ref" }, { key: "status", label: "Status", as: "chip" }],
                       rows: { read: "it", of: "/fields/calls" }, opens: "call" } },
    { c: "drawer", p: { id: "call", title: { row: "/title" }, sub: { row: "/status" }, unfolds: "active", streams: "active|joining|awaiting_admission|requested", says: [{ value: "completed", text: "Completed", mark: "done" }, { value: "requested|joining|awaiting_admission|active", text: "" }, { value: "failed", text: "Not recorded" }] }, kids: [
      { c: "transcript", p: { lines: { read: "lines", of: "" }, connection: "vexa-meetings", call: "recording.media", node: { row: "/key" }, media: { row: "/media" } } },
    ] },
  ] },
};
const ACCOUNT = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Standup", status: "completed", media: "f1" }, { key: M2, title: "Retro", status: "failed" }] } };
const SEGMENTS = { segments: [
  { speaker: "Priya", start: 0, end: 4, text: "Hello" }, { speaker: "Priya", start: 4, end: 9, text: "<b>two</b>" },
  { speaker: "Leo", start: 9, end: 15, text: "Hi Priya" }, { speaker: null, start: 15, end: 18, text: "later" } ] };
function brainOf(slow) {
  const asked = [];
  let release = null;
  return { asked: asked, release: function () { if (release) release() },
    ask: function (call, args) { asked.push([call, JSON.parse(JSON.stringify(args))]);
      if (call === "read") return Promise.resolve(args.key === ACC ? ACCOUNT : null);
      if (call === "connection") {
        const a = args.node === M1 ? SEGMENTS : { segments: [] };
        return slow ? new Promise(function (r) { release = function () { r(a) } }) : Promise.resolve(a);
      }
      return Promise.reject(new Error(call)) },
    media: function (c, k, n, v) { return "/api/connections/" + [c, k, n, v].join("/") },
    href: function (k) { return "/?o=" + k } };
}
function mut(f) { const p = JSON.parse(JSON.stringify(PAGE)); f(p); return check(p, CONTRACT) }
function has(rs, s) { return rs.some(function (x) { return x.indexOf(s) >= 0 }) }

(async function () {
  // ── check ──
  ok("check: a calls table whose row opens a drawer with a transcript passes", check(PAGE, CONTRACT).length === 0, check(PAGE, CONTRACT));
  ok("check: opens that names no drawer is refused", has(mut(function (p) { p.page.kids[0].p.opens = "x" }), "unknown_drawer"));
  ok("check: a pick that names no drawer is refused", has(mut(function (p) { p.reads.lines.pick = "x" }), "unknown_drawer"));
  ok("check: a drawer id is written, never bound", has(mut(function (p) { p.page.kids[1].p.id = { read: "it", of: "/name" } }), "a drawer id is written"));
  ok("check: two drawers with one id are refused", has(mut(function (p) { p.page.kids.push(JSON.parse(JSON.stringify(p.page.kids[1]))) }), "two drawers"));
  ok("check: a drawer is not held in a drawer", has(mut(function (p) { p.page.kids[1].kids.push({ c: "drawer", p: { id: "y" } }) }), "not held in a drawer"));
  ok("check: a row value outside a drawer is refused", has(mut(function (p) { p.page.p.title = { row: "/title" } }), "only inside a drawer"));
  ok("check: a row value in a read that picks no drawer is refused", has(mut(function (p) { delete p.reads.lines.pick }), "only for a drawer's pick"));
  ok("check: a connection read names its connection and call", has(mut(function (p) { delete p.reads.lines.args.connection }), "names its connection")
     && has(mut(function (p) { p.reads.lines.args.call = "Bad Call" }), "names its call"));
  ok("check: a connection read takes no other arg", has(mut(function (p) { p.reads.lines.args.key = "k" }), "unknown arg key"));
  ok("check: each is a list pointer and a shape of pointers", has(mut(function (p) { p.reads.lines.each.shape.who = "speaker" }), "each is"));
  ok("check: a read takes no unknown key", has(mut(function (p) { p.reads.lines.cache = true }), "unknown key cache"));
  ok("check: a transcript's media names its connection, call and node", has(mut(function (p) { delete p.page.kids[1].kids[0].p.node }), "names its connection, call and node"));
  ok("check: a call other than read, projection or connection is still refused", has(mut(function (p) { p.reads.it.call = "press" }), "is not read or projection"));

  // ── draw: the pick read waits for its drawer ──
  const brain = brainOf(true), host = doc.body;
  const target = new Node("main");
  const stop = await watch(doc, target, PAGE, CONTRACT, brain, ACC);
  const page = target.firstChild;
  ok("draw: the pick read is not read before its drawer opens", brain.asked.every(function (a) { return a[0] !== "connection" }), brain.asked);
  const rowsOf = function (pg) { const rs = pg.all("tr").filter(function (t) { return t.className.indexOf("shell-opens") >= 0 });
    return rs.sort(function (a, b) { return a.textContent.indexOf("Standup") >= 0 ? -1 : b.textContent.indexOf("Standup") >= 0 ? 1 : 0 }) };   // Standup first
  const trs = rowsOf(page);
  ok("table: each row opens the drawer, by press or by keyboard", trs.length === 2 && trs[0].getAttribute("tabindex") === "0" && (trs[0].on.keydown || []).length === 1);

  // a press on the record link inside the row goes to the record, not the drawer
  trs[0].fire("click", { target: { closest: function (s) { return s === "a" ? {} : null } } });
  ok("table: a press on the row's link does not open the drawer", host.all("shell-drawer").length === 0);

  trs[0].click(); await settle();
  let panel = host.all("shell-drawer")[0];
  ok("drawer: a row's press opens it docked beside the page (no scrim), titled with the row", !!panel && panel.getAttribute("role") === "complementary"
     && host.all("shell-drawer-scrim").length === 0 && host.all("shell-scrim").length === 0
     && panel.all("shell-title")[0].textContent === "Standup" && panel.all("shell-drawer-sub")[0].textContent === "Completed" && panel.getAttribute("aria-label") === "Standup");
  ok("drawer: while its read is out, a skeleton, not the missing mark", panel.all("shell-skeleton").length === 1 && panel.all("shell-transcript").length === 0);
  const conn = brain.asked.filter(function (a) { return a[0] === "connection" });
  ok("read: the connection call is bound to the picked row's record, nothing else sent", conn.length === 1
     && JSON.stringify(conn[0][1]) === JSON.stringify({ connection: "vexa-meetings", call: "transcript.by_id", node: M1 }), conn);
  brain.release(); await settle();
  panel = host.all("shell-drawer")[0];
  const tr = panel.all("shell-transcript")[0];
  ok("transcript: drawn when the read answers", !!tr);

  // ── the transcript and its player ──
  const turns = tr.all("shell-turn");
  ok("transcript: consecutive lines of one speaker are one turn", turns.length === 3 && turns[0].all("shell-line").length === 2 && turns[1].all("shell-line").length === 1, turns.length);
  ok("transcript: a turn's head is its speaker and its start, digits only", turns[0].all("shell-who")[0].textContent === "Priya" && turns[1].all("shell-time")[0].textContent === "0:09");
  ok("transcript: a speaker the service did not give is the next speaker after the named (Speaker 3), muted", turns[2].all("shell-who")[0].textContent === "Speaker 3" && /shell-who-none/.test(turns[2].all("shell-who")[0].className), turns[2].all("shell-who")[0].textContent);
  ok("transcript: a line is text, never markup", turns[0].all("shell-line")[1].textContent === "<b>two</b>");
  const audio = tr.all("audio")[0];
  ok("player: the recording plays from the core's bytes door, bound to the row's record", !!audio && audio.getAttribute("src") === "/api/connections/vexa-meetings/recording.media/" + M1 + "/f1");
  const play = tr.all("shell-play")[0];
  ok("player: its words are the Shell's", play.getAttribute("aria-label") === LABELS.play && tr.all("shell-scrub")[0].getAttribute("aria-label") === LABELS.position);
  let played = 0; audio.paused = true; audio.play = function () { played++; audio.paused = false; audio.fire("play"); return Promise.resolve() };
  audio.pause = function () { audio.paused = true; audio.fire("pause") };
  const third = turns[1].all("shell-line")[0];
  ok("player: each line with a start seeks, by press or keyboard", third.getAttribute("role") === "button" && third.getAttribute("data-start") === "9");
  third.click();
  ok("player: a line's press plays from its start and marks it", audio.currentTime === 9 && played === 1 && third.className.indexOf("shell-line-now") >= 0
     && third.getAttribute("aria-current") === "true" && play.getAttribute("aria-label") === LABELS.pause);
  audio.currentTime = 2; audio.fire("timeupdate");
  const first = turns[0].all("shell-line")[0];
  ok("player: as it plays, the line playing is marked, the last one unmarked", first.className.indexOf("shell-line-now") >= 0 && third.className.indexOf("shell-line-now") < 0
     && tr.all("shell-player-time")[0].textContent === "0:02");
  play.click();
  ok("player: play and pause from its one button", audio.paused === true && play.getAttribute("aria-label") === LABELS.play);

  // ── the drawer outlives a redraw, and closes ──
  await stop(); const t2 = new Node("main"); const stop2 = await watch(doc, t2, PAGE, CONTRACT, brain, ACC);
  ok("drawer: a redraw of the page keeps it open with its row and its read", host.all("shell-drawer").length === 1
     && host.all("shell-drawer")[0].all("shell-title")[0].textContent === "Standup" && host.all("shell-drawer")[0].all("shell-transcript").length === 1);
  keys.slice().forEach(function (f) { f({ key: "Escape", preventDefault: function () {} }) });
  ok("drawer: Esc never closes it", host.all("shell-drawer").length === 1);
  host.all("shell-drawer")[0].shellClose();

  rowsOf(t2.firstChild)[1].click(); await settle(); brain.release(); await settle();
  panel = host.all("shell-drawer")[0];
  ok("drawer: another row opens it for that row; no recording, no player; no lines, the Shell's none", panel.all("shell-title")[0].textContent === "Retro"
     && panel.all("audio").length === 0 && panel.all("shell-empty")[0].textContent === LABELS.none);
  ok("drawer: no Close, only fold", panel.all("shell-panel-close").length === 0);
  // its page left: the host's shell-leave closes it, since a transcript belongs to its meeting
  leaves.slice().forEach(function (f) { f() });
  ok("drawer: leaving its page closes it", host.all("shell-drawer").length === 0, host.all("shell-drawer").length);
  // a call's transcript never outlives its page, whatever took the page away: open a call page, take the page out of the document
  // with no shell-leave (a draw the host threw away, back, a search jump), and no transcript rail is left
  { const { orphanSweep } = require("../ui/compose.js"), tO = new Node("main");
    const sO = await watch(doc, tO, PAGE, CONTRACT, brain, ACC); rowsOf(tO.firstChild)[0].click(); await settle(); brain.release(); await settle();
    const anc = tO.all("shell-drawer-anchor")[0];
    ok("orphan: the call page's transcript is open, tied to its page's anchor", host.all("shell-drawer").length === 1 && !!anc, host.all("shell-drawer").length);
    anc.isConnected = true; const now0 = Date.now; Date.now = function () { return now0() + 10000 };
    orphanSweep(doc); ok("orphan: while its page is in the document it stays", host.all("shell-drawer").length === 1);
    Date.now = now0; anc.isConnected = false; orphanSweep(doc);
    ok("orphan: a page still being put up has its grace", host.all("shell-drawer").length === 1);
    Date.now = function () { return now0() + 10000 }; orphanSweep(doc); Date.now = now0;
    ok("orphan: its page gone (another page), no transcript rail is left", host.all("shell-drawer").length === 0, host.all("shell-drawer").length);
    await sO(); }
  // a call page's bar asks for its call again (shell-recheck): what was read of it is forgotten, the page read and drawn again
  { const forgot = [], tR = new Node("main"), bR = brainOf(false); bR.forget = function (id) { forgot.push(id) };
    const sR = await watch(doc, tR, PAGE, CONTRACT, bR, ACC); const n0 = bR.asked.filter((a) => a[0] === "read").length;
    tR.fire("shell-recheck", { detail: { id: ACC } }); tR.fire("shell-recheck", { detail: { id: ACC } }); await settle(); await settle();
    const n1 = bR.asked.filter((a) => a[0] === "read").length;
    ok("recheck: the call forgotten, the page read again, one at a time", forgot.length === 1 && forgot[0] === ACC && n1 === n0 + 1 && !!tR.firstChild, [forgot, n0, n1]);
    await sR(); }
  // the same page drawn twice from two copies of its composition (?r= turning into ?o=), each opening its drawer: one
  // drawer in the document, the first one's feeds stopped
  { const pA = new Node("main"), pB = new Node("main");
    const sA = await watch(doc, pA, JSON.parse(JSON.stringify(PAGE)), CONTRACT, brain, ACC); rowsOf(pA.firstChild)[0].click(); await settle(); brain.release(); await settle();
    const sB = await watch(doc, pB, JSON.parse(JSON.stringify(PAGE)), CONTRACT, brain, ACC); rowsOf(pB.firstChild)[0].click(); await settle(); brain.release(); await settle();
    ok("drawer: one in the document, whichever page drew it", host.all("shell-drawer").length === 1 && host.all("shell-transcript").length === 1, host.all("shell-drawer").length);
    host.all("shell-drawer")[0].shellClose(); await sA(); await sB(); }

  await stop2();

  // a refused or failed connection read draws as missing, never as none
  const bad = brainOf(false); bad.ask = function (c, a) { return c === "read" ? Promise.resolve(ACCOUNT) : Promise.reject(new Error("refused")) };
  const t3 = new Node("main"); const stop3 = await watch(doc, t3, PAGE, CONTRACT, bad, ACC);
  rowsOf(t3.firstChild)[0].click(); await settle();
  panel = host.all("shell-drawer")[0];
  ok("drawer: a read the door refused shows the missing mark, not an empty transcript", panel.all("shell-missing")[0].textContent === MISSING && panel.all("shell-empty").length === 0);
  panel.shellClose(); await stop3();

  // LIVE: an active call's transcript is fed through brain.stream (the core's feed door) and updates the open drawer; Close stops it
  ok("live: a live call that is no name is refused", has(mut(function (p) { p.reads.lines.args.live = "Bad Call" }), "live names"));
  ok("live: live on a read that picks no drawer is refused", has(mut(function (p) { p.reads.lines.args.live = "transcript.live"; delete p.reads.lines.pick; p.reads.lines.args.node = M1 }), "live names"));
  { const LIVE = JSON.parse(JSON.stringify(PAGE)); LIVE.reads.lines.args.live = "transcript.live"; LIVE.reads.lines.each.shape.id = "/segment_id";
    ok("live: a read with live passes the check", check(LIVE, CONTRACT).length === 0, check(LIVE, CONTRACT).join(" "));
    const LACC = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Now", status: "active" }] } };
    const lb = brainOf(false), fed = [], stopped = [];
    lb.ask = function (c, a) { lb.asked.push([c, a]); return c === "read" ? Promise.resolve(LACC) : Promise.resolve({ segments: [{ speaker: "Priya", start: 0, end: 4, text: "Hello", segment_id: "s1" }] }) };
    lb.stream = function (a, onLine) { fed.push(a); lb.push = onLine; return function () { stopped.push(a) } };
    const t4 = new Node("main"); const stop4 = await watch(doc, t4, LIVE, CONTRACT, lb, ACC);
    rowsOf(t4.firstChild)[0].click(); await settle(); await settle();
    ok("live: an active call opens the feed with the live call, bound to that row's node", fed.length === 1 && fed[0].call === "transcript.live" && fed[0].node === M1 && fed[0].connection === "vexa-meetings");
    ok("live: the whole-transcript read never carries live", lb.asked.filter(function (x) { return x[0] === "connection" }).every(function (x) { return !("live" in x[1]) }));
    lb.push({ segments: [{ speaker: "Priya", start: 0, end: 4, text: "Hello there", segment_id: "s1" }, { speaker: "Leo", start: 4, end: 7, text: "Hi", segment_id: "s2" }] });
    let panel4 = host.all("shell-drawer")[0], txt = panel4.all("shell-turn-text").map(function (x) { return x.textContent }).join("|") || JSON.stringify(panel4.textContent);
    ok("live: a fed line replaces the line of the same start and adds the new one, in time order", /Hello there/.test(txt) && /Hi/.test(txt) && !/Hello\|/.test(txt.replace("Hello there", "")), txt);
    lb.push({ segments: [{ speaker: "Priya", start: 0, end: 4, text: "Hello there", segment_id: "s1" }, { speaker: "Leo", start: 4, end: 7, text: "Hi", segment_id: "s2" }] });
    panel4 = host.all("shell-drawer")[0];
    const lines4 = panel4.all("shell-line").map(function (x) { return x.textContent });
    ok("live: the stored lines and the feed carry the same segment id: each line is drawn once", lines4.join("|") === "Hello there|Hi", lines4);
    panel4.shellClose();
    ok("live: Close stops the feed", stopped.length === 1);
    await stop4();
    { const twice = JSON.parse(JSON.stringify(LIVE)), DONE0 = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Done", status: "stopping" }] } }, tb = brainOf(false);
      const seg = [{ speaker: "Priya", start: 0, end: 4, text: "Hello", segment_id: "s1" }, { speaker: "Leo", start: 4, end: 7, text: "Hi", segment_id: "s2" }];
      tb.ask = function (c) { return c === "read" ? Promise.resolve(DONE0) : Promise.resolve({ segments: seg.concat(seg) }) }; tb.stream = function () { return function () {} };
      const t7 = new Node("main"); const stop7 = await watch(doc, t7, twice, CONTRACT, tb, ACC);
      rowsOf(t7.firstChild)[0].click(); await settle(); await settle();
      const l7 = host.all("shell-drawer")[0].all("shell-line").map(function (x) { return x.textContent });
      ok("one line per segment id: an answer that holds the call twice (while stopping) draws it once", l7.join("|") === "Hello|Hi", l7);
      host.all("shell-drawer")[0].shellClose(); await stop7();
      const yb = brainOf(false), yes2 = [{ speaker: "Priya", start: 0, end: 1, text: "Yes.", segment_id: "y1" }, { speaker: "Priya", start: 1, end: 2, text: "Yes.", segment_id: "y2" }];
      yb.ask = function (c) { return c === "read" ? Promise.resolve(DONE0) : Promise.resolve({ segments: yes2 }) }; yb.stream = function () { return function () {} };
      const t8 = new Node("main"); const stop8 = await watch(doc, t8, twice, CONTRACT, yb, ACC);
      rowsOf(t8.firstChild)[0].click(); await settle(); await settle();
      const l8 = host.all("shell-drawer")[0].all("shell-line").map(function (x) { return x.textContent });
      ok("a yes said twice stays two lines: two ids, the same words", l8.join("|") === "Yes.|Yes.", l8);
      host.all("shell-drawer")[0].shellClose(); await stop8(); }
    { // a status that moves within the drawer's streams (joining, then waiting): the open dock is drawn with the row as now read
      const SAYS = JSON.parse(JSON.stringify(LIVE)); SAYS.page.kids[1].kids[0].p.says = [{ value: "joining", text: "On its way." }, { value: "awaiting_admission", text: "Waiting to be let in." }]; SAYS.page.kids[1].kids[0].p.live = { row: "/status" }; SAYS.reads.it.watch = true;
      let acc = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Now", status: "joining" }] } }; const mb = brainOf(false);
      mb.ask = function (c) { return c === "read" ? Promise.resolve(JSON.parse(JSON.stringify(acc))) : Promise.resolve({ segments: [] }) }; mb.stream = function () { return function () {} }; const cbs9 = []; mb.watch = function (c, a, cb) { cbs9.push(cb); return function () {} };
      const t9 = new Node("main"); const stop9 = await watch(doc, t9, SAYS, CONTRACT, mb, ACC);
      rowsOf(t9.firstChild)[0].click(); await settle(); await settle();
      const said0 = host.all("shell-drawer")[0].all("shell-empty").map(function (x) { return x.textContent }).join("");
      acc = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Now", status: "awaiting_admission" }] } }; cbs9.forEach(function (f) { f() }); await new Promise(function (r) { setTimeout(r, 1500) }); await settle(); await settle();
      const said1 = host.all("shell-drawer")[0].all("shell-empty").map(function (x) { return x.textContent }).join("");
      ok("dock: a status moved within its streams is drawn as now read (on its way, then waiting)", said0 === "On its way." && said1 === "Waiting to be let in.", [said0, said1]);
      host.all("shell-drawer")[0].shellClose(); await stop9(); }
    { // a call that ended with no line heard, its drawer held in a tab (the call page): the dock stays hidden through a redraw, so it never covers a page that made no room for it
      const TABBED = JSON.parse(JSON.stringify(LIVE)); TABBED.reads.it.watch = true; TABBED.page.kids[1].p.open = "first";
      TABBED.page.kids = [{ c: "tabs", p: { id: "m" }, kids: [{ c: "tab", p: { label: "Call" }, kids: TABBED.page.kids }] }];
      const FAILED = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Gone", status: "failed" }] } }, fb = brainOf(false), cbsF = [];
      fb.ask = function (c) { return c === "read" ? Promise.resolve(JSON.parse(JSON.stringify(FAILED))) : Promise.resolve({ segments: [] }) }; fb.stream = function () { return function () {} };
      fb.watch = function (c, a, cb) { cbsF.push(cb); return function () {} };
      const tF = new Node("main"); const stopF = await watch(doc, tF, TABBED, CONTRACT, fb, ACC); await settle(); await settle();
      const pF = host.all("shell-drawer")[0], h0 = !!pF && pF.hidden;
      cbsF.forEach(function (f) { f() }); await new Promise(function (r) { setTimeout(r, 1500) }); await settle(); await settle();
      const pF1 = host.all("shell-drawer")[0];
      ok("dock: no line heard, held in a tab: hidden, and still hidden after a redraw", !!pF && h0 === true && !!pF1 && pF1.hidden === true, [!!pF, h0, pF1 && pF1.hidden]);
      if (pF1 && pF1.shellClose) pF1.shellClose(); await stopF(); }
    const DONE = { name: "Larkfield", fields: { calls: [{ key: M1, title: "Done", status: "completed" }] } }, db = brainOf(false), fed2 = [];
    db.ask = function (c) { return c === "read" ? Promise.resolve(DONE) : Promise.resolve({ segments: [] }) }; db.stream = function (a) { fed2.push(a); return function () {} };
    const t5 = new Node("main"); const stop5 = await watch(doc, t5, LIVE, CONTRACT, db, ACC);
    rowsOf(t5.firstChild)[0].click(); await settle(); await settle();
    ok("live: a call that ended reads the whole transcript and opens no feed", fed2.length === 0);
    host.all("shell-drawer")[0].shellClose(); await stop5();
  }

  // ── the dock: open="first" opens it with the table's first row; Close keeps it closed on that page ──
  {
    ok("check: a drawer's open is first or absent", check(JSON.parse(JSON.stringify(PAGE)), CONTRACT).length === 0
       && mut(function (p) { p.page.kids[1].p.open = "first" }).length === 0 && mut(function (p) { p.page.kids[1].p.open = "always" }).length > 0);
    const OPENS = JSON.parse(JSON.stringify(PAGE)); OPENS.page.kids[1].p.open = "first";
    const b6 = brainOf(false), t6 = new Node("main"); const stop6 = await watch(doc, t6, OPENS, CONTRACT, b6, ACC); await settle(); await settle();
    const d6 = host.all("shell-drawer")[0];
    ok("dock: open=first opens it with the first row, reading its transcript", !!d6 && d6.all("shell-title")[0].textContent === "Standup"
       && b6.asked.some(function (a) { return a[0] === "connection" && a[1].node === M1 }), b6.asked);
    ok("dock: docked, not modal: no scrim, and a resize edge", !!d6 && host.all("shell-scrim").length === 0 && d6.all("shell-dock-grip").length === 1);
    ok("dock: its head has Copy and Collapse, no Close", !!d6 && d6.all("shell-dock-copy").length === 1 && d6.all("shell-dock-fold").length === 1 && d6.all("shell-panel-close").length === 0);
    d6.shellClose();
    if (t6.redraw) t6.redraw();
    await settle();
    ok("dock: closed by the person, it does not open itself again", host.all("shell-drawer").length === 0);
    await stop6();
  }

  console.log("drawer " + (failed ? "FAILED " + failed : "all passed"));
  process.exit(failed ? 1 : 0);
})();
