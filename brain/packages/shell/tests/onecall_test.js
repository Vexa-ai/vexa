// node brain/packages/shell/tests/onecall_test.js · host.js: a call the calendar planned and its bot's record are one call
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const id = (n) => `${n}${n}${n}${n}${n}${n}${n}${n}-1111-4111-8111-111111111111`, P = id("1"), B = id("2"), P2 = id("3"), BR = id("4"), PE = id("5");
let recs = {
  [P]: { kind: "Meeting", status: "scheduled", title: "With Ruth", prep: "ready", started_at: "2026-12-11T12:30:00Z", meeting_url: "https://meet.google.com/abc-defg-hij" },
  [P2]: { kind: "Meeting", status: "scheduled", title: "Again", started_at: "2026-12-11T14:00:00Z", meeting_url: "https://meet.google.com/abc-defg-hij" },
  [B]: { kind: "Meeting", status: "completed", vexa_id: 7, native_meeting_id: "abc-defg-hij", requested_at: "2026-12-11T12:28:00Z", started_at: "2026-12-11T12:30:05Z" } };
const ends = { [P]: [{ id: P, links: [{ kind: 103, dir: "in", node: { id: BR, body: JSON.stringify({ kind: "Brief" }) } }, { kind: 105, dir: "in", node: { id: PE, body: JSON.stringify({ kind: "Person", name: "Ruth" }) } }] }],
               [B]: [{ id: B, links: [{ kind: 105, dir: "in", node: { id: PE, body: JSON.stringify({ kind: "Person", name: "Ruth" }) } }] }] };
// Calls' same, as its Meetings view ships it: the engine names no kind, field or state of its own
const SAME = { lends: { where: { all: [{ path: "record.status", op: "in", value: ["scheduled", "no_show"] }, { path: "record.vexa_id", op: "missing" }] }, at: "started_at" },
  drawn: { where: { all: [{ path: "record.vexa_id", op: "exists" }, { path: "record.native_meeting_id", op: "exists" }] }, at: ["requested_at", "started_at"], last: { all: [{ path: "record.status", op: "eq", value: "failed" }] } },
  said: 103, match: { lends: "meeting_url", holds: "native_meeting_id", min: 6 }, within: 7200, ahead: 900, fill: ["title", "prep", "goal", "attendees", "meeting_url"] };
let view = { same: SAME }; const finds = [];
const mk = () => { const b = host.makeBrain(f, () => {}); b.operator = () => Promise.resolve("op");
  b.byKey = (k) => Promise.resolve(k === "type:Meeting" ? { vouched: true, by: "op", body: JSON.stringify({ kind: "Type", list_view: view }) } : null); return b };
const node = (i) => Object.assign({ id: i, rev: 1, facts: [], links: [], body: JSON.stringify(recs[i]) }, ends[i] ? {} : {});
const f = (u) => { const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) }), q = new URL("http://h" + u).searchParams;
  if (u.startsWith("/v1/find?kind=Meeting")) { finds.push(JSON.parse(q.get("where")));
    const holds = (b, w) => w.all ? w.all.every((c) => holds(b, c)) : w.any ? w.any.some((c) => holds(b, c)) : ((v) => w.op === "eq" ? v === w.value : w.op === "in" ? w.value.includes(v) : w.op === "ge" ? v >= w.value : w.op === "le" ? v <= w.value : w.op === "missing" ? v === undefined : v !== undefined)(b[w.path.slice(7)]);
    return j({ results: Object.keys(recs).filter((i) => holds(recs[i], JSON.parse(q.get("where")))).map((i) => ({ id: i })), cursor: null }) }
  if (u.startsWith("/v1/nodes?")) return j({ nodes: q.get("ids").split(",").filter((i) => recs[i]).map(node) });
  const m = /^\/v1\/node\/([^?]+)/.exec(u); if (m && recs[m[1]]) return j(q.get("ends") ? Object.assign(node(m[1]), ends[m[1]][0]) : node(m[1]));
  return Promise.reject(new Error(u)) };
(async () => {
  let b = mk();
  ok("a bot's call finds its plan, the nearest in time", (await b.twin(await b.byId(B)) || {}).id === P);
  ok("the plan finds its call", (await b.twin(await b.byId(P)) || {}).id === B);
  ok("a later plan with the same link is not that call", await b.twin(await b.byId(P2)) === null);
  recs[B].requested_at = "2026-12-11T13:20:00Z"; b = mk();
  ok("sent again late, it is the call that began, not the next one", (await b.twin(await b.byId(B)) || {}).id === P && await b.twin(await b.byId(P2)) === null);
  recs[B].requested_at = "2026-12-11T12:28:00Z"; b = mk();
  const r = await b.ask("read", { key: B });
  ok("the call is named as it was planned, and has its brief", r.name === "With Ruth" && r.fields.prep === "ready" && r.fields.status === "completed", r);
  b.projections.V = { reads: [{ read: { facts: [], ends_any: true } }], shape: {
    brief: { $each: { $ends: "/", kind: "Brief" }, pick: { key: { $str: "@/id" } } }, people: { $each: { $ends: "/", kind: "Person" }, pick: { key: { $str: "@/id" } } } } };
  const v = (await b.ask("projection", { name: "V", params: { key: B } }))[0];
  ok("its page has the plan's brief, and each person once", v.brief.length === 1 && v.people.length === 1, v);
  recs[B].title = "Mine"; b = mk();
  ok("its own title stands", (await b.ask("read", { key: B })).name === "Mine");
  recs[B].native_meeting_id = "zzz-zzzz-zzz"; b = mk();
  ok("another call is left alone", await b.twin(await b.byId(B)) === null && await b.twin(await b.byId(P)) === null);
  recs[B].native_meeting_id = "abc-defg-hij"; delete recs[B].title; b = mk();
  ok("the finds carry the view's where unchanged", (await b.twin(await b.byId(B)) || {}).id === P && finds.some((w) => JSON.stringify(w.all[0]) === JSON.stringify(SAME.lends.where)), finds);
  recs[B].native_meeting_id = "abc"; recs[P].meeting_url = "https://x/abc"; b = mk();
  ok("a held text shorter than match.min matches nothing", await b.twin(await b.byId(B)) === null);
  recs[B].native_meeting_id = "abc-defg-hij"; recs[P].meeting_url = "https://meet.google.com/abc-defg-hij";
  view = {}; b = mk();
  ok("a kind whose view has no same: each record stands alone", await b.twin(await b.byId(B)) === null && await b.twin(await b.byId(P)) === null && (await b.ask("read", { key: B })).fields.prep === undefined);
  view = { same: Object.assign({}, SAME, { within: 5 }) }; b = mk();
  ok("a same outside the contract is no same", await b.twin(await b.byId(B)) === null && host.sameOf(view, "Meeting") === null);
  view = { same: SAME };
  const s = host.sameOf(view, "Meeting"), rows = [P, B, P2].map((i) => ({ id: i, body: JSON.stringify(recs[i]) })), one = host.oneEach(rows, s);
  ok("a list: the lender whose drawn record is there is no row, the drawn row takes its words", one.length === 2 && one.some((r) => r.id === B && r.body.title === "With Ruth" && r.body.prep === "ready") && one.some((r) => r.id === P2) && !one.some((r) => r.id === P), one);
  ok("a list with no same is as read", host.oneEach(rows, null).length === 3);
  console.log(fails ? fails + " failed" : "onecall all passed"); process.exit(fails ? 1 : 0);
})();
