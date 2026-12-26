/* a planned call's card (compose.js planBar, host.js planOf) and the drawer's tie to its page (orphaned). Made-up answers, a small DOM. */
const C = require("../ui/compose.js"), H = require("../ui/host.js"), { WORDS } = require("./compiled.js"), W = require("../ui/words.js").shellWords().SENTENCES;
let bad = 0; const ok = (n, c, x) => { console.log((c ? "ok   " : "FAIL ") + n + (c ? "" : "  " + JSON.stringify(x))); if (!c) bad++ };
// planOf: what the brain's records say
const iso = (m) => new Date(Date.now() + m * 6e4).toISOString();
// the plan bar's data as Calls ships it (follow, joins)
const PLAN = { follow: "watch", finds: [{ name: "account", kind: "CalendarAccount", by: "connection_id", from: "account" }], joins: [{"key": "off", "where": "{\"all\":[{\"path\":\"record.bots_join\",\"op\":\"eq\",\"value\":\"off\"}]}"}, {"key": "not_planned", "where": "{\"any\":[{\"path\":\"record.calendar_event\",\"op\":\"missing\"},{\"path\":\"watch\",\"op\":\"missing\"},{\"path\":\"watch.state\",\"op\":\"ne\",\"value\":\"active\"}]}"}, {"key": "yes", "where": "{\"all\":[{\"path\":\"record.bots_join\",\"op\":\"eq\",\"value\":\"on\"}]}"}, {"key": "unknown", "where": "{\"all\":[{\"path\":\"account\",\"op\":\"missing\"}]}"}, {"key": "yes", "where": "{\"all\":[{\"path\":\"account.bots_join\",\"op\":\"eq\",\"value\":true}]}"}, {"key": "account_off", "where": "{}"}] };
const SAME = { lends: { where: { all: [{ path: "record.status", op: "in", value: ["scheduled", "no_show"] }, { path: "record.vexa_id", op: "missing" }] }, at: "started_at" },
  drawn: { where: { all: [{ path: "record.vexa_id", op: "exists" }, { path: "record.native_meeting_id", op: "exists" }] }, at: ["requested_at", "started_at"], last: { all: [{ path: "record.status", op: "eq", value: "failed" }] } },
  said: 103, match: { lends: "meeting_url", holds: "native_meeting_id", min: 6 }, within: 7200, ahead: 900, fill: ["title", "prep", "goal", "attendees", "meeting_url"] };
const CAL = { kind: "Meeting", status: "scheduled", scheduled_at: iso(5), started_at: iso(5), calendar_event: "e1", watch: "w", account: "c1", bots_join: "calendar", meeting_url: "https://meet.google.com/abc-defg-hij", platform: "google_meet" };
async function planOf(m, watch, account, bot, o) {
  o = o || {};
  const N = { m, w: watch, c: account, b: bot };
  const node = (id) => N[id] && { id, rev: 3, body: JSON.stringify(N[id]), facts: [], links: [] };
  const uuid = { m: "00000000-0000-4000-8000-000000000001", w: "00000000-0000-4000-8000-000000000002", c: "00000000-0000-4000-8000-000000000003", b: "00000000-0000-4000-8000-000000000004" };
  if (m.watch) m = N.m = Object.assign({}, m, { watch: uuid.w });
  const byU = {}; Object.keys(uuid).forEach((k) => { if (N[k]) byU[uuid[k]] = Object.assign(node(k), { id: uuid[k] }) });
  const answer = (path) => {
    const u = new URL("http://x" + path), ids = (u.searchParams.get("ids") || "").split(",").filter(Boolean);
    if (u.pathname === "/v1/nodes") return { nodes: ids.map((i) => byU[i]).filter(Boolean) };
    if (u.pathname.indexOf("/v1/node/") === 0) return byU[u.pathname.slice(9)] || null;
    if (u.pathname === "/v1/find") { const k = u.searchParams.get("kind"), w = u.searchParams.get("where") || "";
      if (k === "CalendarAccount") return /connection_id/.test(w) && /"c1"/.test(w) ? { results: account === "two" ? [{ id: uuid.c }, { id: uuid.w }] : account === "fail" ? null : account ? [{ id: uuid.c }] : [] } : { results: [] };
      if (k === "Meeting") return { results: /vexa_id","op":"exists/.test(w) ? (bot ? [{ id: uuid.b }] : []) : [{ id: uuid.m }] } }
    return {};
  };
  const b = H.makeBrain((path) => { const a = answer(path); return Promise.resolve({ ok: a !== null, status: a === null ? 404 : 200, headers: { get: () => null }, json: () => Promise.resolve(a), text: () => Promise.resolve(JSON.stringify(a)) }) });
  b.operator = () => Promise.resolve("op");   // the Meeting Type carries Calls' same: which record is the plan's call
  b.byKey = (k) => Promise.resolve(k === "type:Meeting" ? { vouched: true, by: "op", body: JSON.stringify({ kind: "Type", list_view: { same: SAME } }) } : null);
  if (o.linked) byU[uuid.m].links = [{ id: uuid.b, kind: 103, dir: "in", readable: true }];
  return b.planOf(uuid.m, !!o.again, o.sent && uuid.b, PLAN);
}
(async () => {
  const on = { kind: "Watch", state: "active", connection_id: "c1" }, yes = { kind: "CalendarAccount", connection_id: "c1", bots_join: true }, no = { kind: "CalendarAccount", connection_id: "c1", bots_join: false };
  const j = async (...a) => (await planOf(...a) || {}).joins;
  ok("its calendar's switch on: the bot comes", await j(CAL, on, yes) === "yes");
  ok("its calendar's switch off: it does not", await j(CAL, on, no) === "account_off");
  ok("the call's own switch off wins", await j({ ...CAL, bots_join: "off" }, on, yes) === "off");
  ok("the call's own switch on wins over its calendar's", await j({ ...CAL, bots_join: "on" }, on, no) === "yes");
  ok("a disconnected calendar sends nothing", await j(CAL, { ...on, state: "stopped" }, yes) === "not_planned");
  ok("a call with no calendar behind it", await j({ ...CAL, calendar_event: undefined }, on, yes) === "not_planned");
  ok("an account that cannot be read is not promised", await j(CAL, on, null) === "unknown");
  ok("a plan whose account is not on it yet is not promised", await j({ ...CAL, account: undefined }, on, yes) === "unknown");
  ok("its account found by its code: two accounts with one code are not promised", await j(CAL, on, "two") === "unknown");
  ok("a find that fails is not promised", await j(CAL, on, "fail") === "unknown");
  ok("a plan whose watch cannot be read is not promised", await j(CAL, null, yes) === "unknown");
  ok("a plan with no watch at all is not planned", await j({ ...CAL, watch: undefined }, on, yes) === "not_planned");
  const bot = { kind: "Meeting", vexa_id: 5, native_meeting_id: "abc-defg-hij", platform: "google_meet", status: "active", requested_at: iso(4), started_at: iso(5) };
  for (const status of ["scheduled", "no_show"]) { const o = await planOf({ ...CAL, status }, on, yes, bot); ok("the bot's own record is found for its plan (" + status + ")", o && o.bot && o.bot.status === "active" && !!o.bot_id, o) }
  { const bare = { ...CAL, meeting_url: undefined };   // the invite held no link, the bot was sent by a pasted one
    let o = await planOf(bare, on, yes, bot); ok("no link and nothing that says so: no bot is claimed", o && !o.bot, o);
    o = await planOf(bare, on, yes, bot, { linked: true }); ok("a bot linked About its plan is its call with no link in the invite", o && o.bot && o.bot.status === "active", o);
    o = await planOf(bare, on, yes, bot, { sent: true, again: true }); ok("the bot this page sent is its call, linked or not", o && o.bot && o.bot.status === "active", o);
    ok("the platforms are named by their table", /\{platforms\}/.test(W.plan_no_link_why) && /\{platforms\}/.test(W.plan_paste_hint) && !/Zoom|Teams/.test(W.plan_no_link_why + W.plan_paste_hint)) }
  // the drawer's tie
  const at = (c) => ({ isConnected: c }), old = Date.now() - 60000;
  ok("drawer: its first page gone, its redraw up: it stays", C.orphaned({ anchors: [at(false), at(true)], born: old }, Date.now()) === false);
  ok("drawer: no drawing of its page is up: it goes", C.orphaned({ anchors: [at(false), at(false)], born: old }, Date.now()) === true);
  ok("drawer: a page still being put up has time", C.orphaned({ anchors: [at(false)], born: Date.now() }, Date.now()) === false);
  // the words
  ["plan_will", "plan_off", "plan_no_link", "plan_late", "plan_by_hand", "plan_unknown", "words_listening", "words_waiting", "call_no_words", "call_step_plan", "call_step_rec"].forEach((k) => { if (!W[k]) ok("word " + k, false) });
  console.log(bad ? bad + " failed" : "planbar all passed"); process.exit(bad ? 1 : 0);
})();
