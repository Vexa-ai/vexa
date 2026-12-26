// node brain/packages/shell/tests/connectfirst_test.js · a refusal “connect first”: host.js marks it with its connection, and brain.connectGrant
// reads the person's own Grant at their own key (of=me) and starts its sign-in, Google's address only. The own key, because a list
// read may hold everyone's Grants and miss the person's own, and find cuts bodies to 200 characters.
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const ME = "11111111-1111-4111-8111-111111111111", AUT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const GID = "33333333-3333-4333-8333-333333333333";
const uid = (i) => "%s-0000-4000-8000-000000000000".replace("%s", ("0000000" + i).slice(-8));
const res = (status, j) => Promise.resolve({ ok: status >= 200 && status < 300, status: status, json: () => Promise.resolve(j) });
const body = (cn, person) => JSON.stringify({ kind: "Grant", connection: cn, person: person, automation: AUT, expires: "2027-03-13T00:00:00Z" });
function fetcher(o) {
  const asked = [];
  const f = (u, opt) => {
    asked.push({ u: u, m: (opt && opt.method) || "GET" });
    if (/^\/api\/connections\/[a-z-]+$/.test(u)) return res(409, { status: "refused", reason: o.reason || "connect first" });
    if (/\/v1\/whoami/.test(u)) return res(200, { caller: ME });
    if (/\/v1\/find\?kind=Grant/.test(u)) return res(200, { results: (o.list || []).map((r) => Object.assign({}, r, { body: r.body.slice(0, 200) })) });   // find cuts bodies
    let m = /\/v1\/nodes\?key=([^&]+)&of=me/.exec(u);
    if (m) { const n = (o.own || {})[decodeURIComponent(m[1])]; return n ? res(200, { nodes: [n] }) : res(404, { error: "not found" }) }
    if (/\/api\/connections\/broker-grants\//.test(u)) return res(200, { authorize_url: o.url });
    return res(404, {});
  };
  return { f: f, asked: asked };
}
const others = (cn, n) => Array.from({ length: n }, (_, i) => ({ id: uid(i), by: uid(i), body: body(cn, uid(i)) }));
const GOOGLE = "https://accounts.google.com/o/oauth2/v2/auth?state=s";
(async () => {
  let x = fetcher({}), b = host.makeBrain(x.f, () => {});
  let err = await b.ask("connection", { connection: "vexa-meetings", call: "bot.start", args: { meeting_url: "https://meet.google.com/abc-defg-hij" } }).then(() => null, (e) => e);
  ok("a 409 “connect first” is refused and names its connection", err && err.refused && err.connect === "vexa-meetings" && err.message === "connect first", err && { m: err.message, c: err.connect });
  x = fetcher({ reason: "not found" }); b = host.makeBrain(x.f, () => {});
  err = await b.ask("connection", { connection: "vexa-meetings", call: "bot.start", args: {} }).then(() => null, (e) => e);
  ok("any other refusal offers no Connect", err && !err.connect, err && err.connect);

  const own = {}; own["grant:vexa-meetings:" + AUT] = { id: GID, by: ME, body: body("vexa-meetings", ME) };
  x = fetcher({ list: others("vexa-meetings", 60), own: own, url: GOOGLE }); b = host.makeBrain(x.f, () => {});
  let u = await b.connectGrant("vexa-meetings").then((v) => v, (e) => "ERR " + e.message);
  ok("60 others' Grants first, the person's own in none of them: it is read at their own key and its sign-in started",
     u === GOOGLE && x.asked.some((a) => a.m === "POST" && a.u === "/api/connections/broker-grants/" + GID + "/connect")
     && x.asked.filter((a) => a.m === "POST").length === 1, { u: u, posts: x.asked.filter((a) => a.m === "POST") });

  const LONG = "a-connection-named-at-the-full-length-41";
  const own2 = {}; own2["grant:" + LONG + ":" + AUT] = { id: GID, by: ME, body: body(LONG, ME) };
  x = fetcher({ list: others(LONG, 3), own: own2, url: GOOGLE }); b = host.makeBrain(x.f, () => {});
  u = await b.connectGrant(LONG).then((v) => v, (e) => "ERR " + e.message);
  ok("a connection name of 41 characters: the automation still read from a cut body, the Grant whole at its key", u === GOOGLE, u);

  const forged = {}; forged["grant:vexa-meetings:" + AUT] = { id: GID, by: uid(7), body: body("vexa-meetings", ME) };
  x = fetcher({ list: others("vexa-meetings", 2), own: forged, url: GOOGLE }); b = host.makeBrain(x.f, () => {});
  ok("a record at the person's key that someone else wrote is not their Grant: nothing posted",
     (await b.connectGrant("vexa-meetings").then(() => "opened", (e) => e.message)) === "sign in again" && !x.asked.some((a) => a.m === "POST"));

  x = fetcher({ list: others("vexa-meetings", 2), own: own, url: "https://evil.example/phish" }); b = host.makeBrain(x.f, () => {});
  ok("an address that is not Google's is never opened", (await b.connectGrant("vexa-meetings").then(() => "opened", () => "refused")) === "refused");
  x = fetcher({ list: others("vexa-meetings", 2), own: {} }); b = host.makeBrain(x.f, () => {});
  ok("no Grant of their own: “sign in again”, nothing posted", (await b.connectGrant("vexa-meetings").then(() => "", (e) => e.message)) === "sign in again" && !x.asked.some((a) => a.m === "POST"));
  x = fetcher({ list: [], own: own }); b = host.makeBrain(x.f, () => {});
  ok("no Grant on the connection at all: “sign in again”", (await b.connectGrant("vexa-meetings").then(() => "", (e) => e.message)) === "sign in again");
  ok("a bad connection name is refused before any read", (await b.connectGrant("../x").then(() => "", (e) => e.message)) === "connection");
  console.log(fails ? fails + " failed" : "connectfirst all passed"); process.exit(fails ? 1 : 0);
})();
