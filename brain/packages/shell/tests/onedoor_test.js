// node brain/packages/shell/tests/onedoor_test.js · every request that changes something goes out through one door (host.js send), and only
// as the person the page was loaded for: the session is a cookie every tab shares, so an open page may be signed in as someone else
const fs = require("fs"), path = require("path"), UI = path.join(__dirname, "..", "ui");
global.shellWhen = { day: (v) => String(v).slice(0, 10) };
global.shellCatalog = require("../ui/catalog.js");
const host = require("../ui/host.js"), side = require("../ui/sidebar.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222", N = "33333333-3333-4333-8333-333333333333";
const res = (status, j) => Promise.resolve({ ok: status >= 200 && status < 300, status: status, json: () => Promise.resolve(j) });
function page(during) {
  const x = { who: A, sent: [], out: 0 };
  x.brain = host.makeBrain((u, o) => {
    if (/\/whoami/.test(u)) return x.who === null ? res(401, {}) : x.who === "down" ? Promise.reject(new Error("down")) : res(200, { caller: x.who });
    if (o && o.method === "POST") { x.sent.push(u); if (during) during(x); return res(200, { status: "ok", answer: {}, results: [], content: [{ text: '{"id":"' + N + '"}' }] }) }
    return res(404, {});
  }, () => { x.out++ });
  return x;
}
const doors = {
  "a write": (b) => b.write([{ op: "node", key: "Pins", body: {} }]), "a tool": (b) => b.tool("onboard_me", {}),
  "a connection": (b) => b.ask("connection", { connection: "svc", call: "do.it", args: {} }), "a setting": (b) => b.setSetting("k", 1),
  "a disconnect": (b) => b.disconnect("svc"), "an account change": (b) => b.account("/api/account/delete/cancel", { method: "POST" }) };
(async () => {
  for (const [name, go] of Object.entries(doors)) {
    const x = page(); await x.brain.whoami();
    await go(x.brain); ok(name + ": the same person, it goes out", x.sent.length === 1, x.sent);
    for (const [who, say] of [[B, "someone else signed in"], [null, "signed out"], ["down", "no answer who it is"]]) {
      x.who = who; const e = await Promise.resolve(go(x.brain)).then(() => null, (e) => e);
      ok(name + ": " + say + ", refused and nothing sent", e instanceof Error && x.sent.length === 1, [String(e), x.sent.length]);
    }
    x.who = A; await go(x.brain); ok(name + ": the first person back, it goes out again", x.sent.length === 2, x.sent);
  }
  let x = page((y) => { y.who = B }); await x.brain.whoami();
  let e = await x.brain.tool("onboard_me", {}).then(() => null, (e) => e);
  ok("a tool: the session changed while it ran, its answer is not given to the page", e instanceof Error && x.sent.length === 1, String(e));
  x = page(); await x.brain.whoami(); x.who = B; await x.brain.freshWhoami(); x.brain.again({ epoch: -1 });
  e = await x.brain.write([]).then(() => null, (e) => e);
  ok("who the page was loaded for is never taken again from a later answer", e instanceof Error && !x.sent.length);
  x = page(); await x.brain.whoami(); x.who = B; e = await x.brain.account("/api/account/delete", { credentials: "same-origin" });
  ok("the account door's own read is not a change", e.status === 404 && !x.sent.length);
  // the test door: an old tab of A's, B signed in since
  const T = "44444444-4444-4444-8444-444444444444";
  x = page(); await x.brain.whoami();
  let asked = 0; const list = (during) => { const y = { who: A }; y.brain = host.makeBrain((u, o) => {
    if (/\/whoami/.test(u)) return res(200, { caller: y.who });
    if (/test-accounts/.test(u)) { asked++; const w = y.who; if (during) during(y); return res(200, { accounts: [{ person: w === A ? T : N, n: "x", at: "" }] }) }
    if (o && o.method === "POST") { (y.sent = y.sent || []).push(u); if (/test\/back/.test(u)) y.who = y.backTo || B; return res(/new/.test(u) ? 201 : 200, {}) }
    return res(404, {}) }, () => {}); return y };
  let y = list(); await y.brain.whoami(); let l = await y.brain.testAccounts();
  ok("the owner's own test users: listed", l.length === 1 && l[0].id === T, l);
  y.who = B; asked = 0; l = await y.brain.testAccounts();
  ok("someone else signed in: their test users are never asked for", l.length === 0 && asked === 0, [l, asked]);
  y = list((z) => { z.who = B }); await y.brain.whoami(); l = await y.brain.testAccounts();
  ok("someone else signs in while the list is read: nothing is shown", l.length === 0, l);
  for (const [what, id] of [["drop", N], ["try", null], ["back", T], ["again", T], ["stop", T]]) {
    y = list(); await y.brain.whoami(); y.who = B; const r = await side.testPress(what, y.brain.testStep, id, A);
    ok(what + ": an old tab, someone else signed in: nothing sent, and why is said", !y.sent && !r.go && r.why === "the session changed", [y.sent, r]);
  }
  // in a test user's own page (loaded for T): back changes the session on purpose, to its owner A, and to no one else
  for (const [what, n] of [["back", 1], ["stop", 2], ["again", 3]]) {
    y = list(); y.who = T; y.backTo = A; await y.brain.whoami(); let r = await side.testPress(what, y.brain.testStep, T, A);
    ok(what + ": from the test user, back to its owner, every step goes out", (y.sent || []).length === n && r.go && !r.why, [y.sent, r]);
    y = list(); y.who = T; y.backTo = B; await y.brain.whoami(); r = await side.testPress(what, y.brain.testStep, T, A);
    ok(what + ": back landed on someone else: no step after it is sent", (y.sent || []).length === 1 && r.go && (n === 1 || r.why === "the session changed"), [y.sent, r]);
  }
  // a question on its way is never used for a later press: the first press's answer (A) comes in after B signed in and pressed again
  const held = []; let who = A, sent = 0; const slow = host.makeBrain((u, o) => {
    if (/\/whoami/.test(u)) { const w = who; return new Promise((go) => { const f = () => res(200, { caller: w }).then(go); if (sent < 0) f(); else held.push(f) }) }
    if (o && o.method === "POST") { sent++; return res(200, { results: [] }) } return res(404, {}) }, () => {});
  const first = slow.whoami(); await new Promise((r) => setTimeout(r, 0)); held.splice(0).forEach((f) => f()); await first;
  const p1 = slow.write([]).then(() => "sent", String); await new Promise((r) => setTimeout(r, 0));
  who = B; const p2 = slow.write([]).then(() => "sent", String); await new Promise((r) => setTimeout(r, 0));
  ok("two presses: each asks who is signed in for itself", held.length === 2, held.length); held.splice(0).forEach((f) => f());
  const both = await Promise.all([p1, p2]); ok("the second press is judged by its own answer", both[0] === "sent" && /session changed/.test(both[1]) && sent === 1, [both, sent]);
  // the source: no request with a method, and no session write, past the door
  const src = (f) => fs.readFileSync(path.join(UI, f), "utf8");
  const files = fs.readdirSync(UI).filter((f) => f.endsWith(".js") && f !== "catalog.js"), past = [];
  files.forEach((f) => src(f).split("\n").forEach((l, i, all) => {
    if (!/method: *["'](POST|PUT|PATCH|DELETE)["']/.test(l)) return;
    if (/\bsend\(/.test(l) && f === "host.js") return;
    past.push(f + ": " + (l.match(/(fetchFn|fetch|:|\?) *\(?["{][^,]{0,40}/) || [l.trim()])[0]);
    all.length;
  }));
  // what stays past it: sign-out (whoever is signed in may), and the requests of testPress and
  // accountAsk, whose fetch is brain.testStep and brain.account: the same door
  ok("the only requests past the door are the three named", past.length === 4 && past.filter((p) => /^host/.test(p)).length === 1 && /signout/.test(src("host.js").split("\n").find((l) => /method: "POST"/.test(l) && !/\bsend\(/.test(l))), past);
  ok("the frame is given the guarded account door", /accountDoor: brain\.account,/.test(src("host.js")));
  ok("the frame is given the guarded test door", /testDoor: brain\.testStep,/.test(src("host.js")) && !/Door: win\.fetch/.test(src("host.js")));
  ok("the frame's write is the brain's", /write: function \(ops\) \{[^]{0,240}return brain\.write\(ops\)/.test(src("host.js")));
  ok("no beacon, no XHR", files.every((f) => !/sendBeacon|XMLHttpRequest/.test(src(f))));
  ok("the door asks right before it sends", /return sameStill\(auth, as\)\.then\(function \(\) \{ return fetchFn\(path, init\) \}\)/.test(src("host.js")));
  ok("nothing is left to check in the frame", side.writeAs === undefined);
  process.exit(fails ? 1 : 0);
})();
