// node brain/packages/shell/tests/brandarg_test.js · the brand part: a call it names carries the person's own name
// for {brand}, else the face's brand name, in the argument it names, unless the page gave one; with neither nothing is added
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } };
global.shellCatalog = require("../ui/catalog.js");
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const res = (status, j) => Promise.resolve({ ok: status >= 200 && status < 300, status: status, json: () => Promise.resolve(j) });
function fetcher() {
  const sent = [];
  const f = (u, opt) => {
    if (/^\/api\/connections\/[a-z-]+$/.test(u) && opt && opt.method === "POST") { sent.push({ u: u, body: JSON.parse(opt.body) }); return res(200, { id: 1 }) }
    if (/^\/v1\/whoami/.test(u)) return res(200, { caller: "me" });
    return res(404, {});
  };
  return { f: f, sent: sent };
}
const URL = "https://meet.google.com/abc-defg-hij";
(async () => {
  const send = async (name, call, args) => {
    const x = fetcher(), b = host.makeBrain(x.f, () => {});
    if (name !== undefined) b.brandArg = () => name;
    await b.ask("connection", { connection: "vexa-meetings", call: call || "bot.start", args: args || { meeting_url: URL } }).then(null, () => null);
    return x.sent[0] && x.sent[0].body;
  };
  let s = await send("Larkfield Notes");
  ok("a face's name goes into bot.start as bot_name", s && s.args.bot_name === "Larkfield Notes" && s.args.meeting_url === URL, s);
  s = await send("Ruth's notes");
  ok("the person's own name, as given", s && s.args.bot_name === "Ruth's notes", s);
  s = await send(null);
  ok("no name chosen: nothing added, the service's default stands", s && !("bot_name" in s.args), s);
  s = await send(undefined);
  ok("no frame yet: nothing added", s && !("bot_name" in s.args), s);
  s = await send("Larkfield Notes", "bot.start", { meeting_url: URL, bot_name: "Given" });
  ok("a name the page gave is kept", s && s.args.bot_name === "Given", s);
  s = await send("Larkfield Notes", "bot.stop", { platform: "google_meet", native_meeting_id: "abc-defg-hij" });
  ok("a call the part does not name is sent as it was", s && !("bot_name" in s.args), s);
  const args = { meeting_url: URL }; s = await send("Larkfield Notes", "bot.start", args);
  ok("the page's own args object is not changed", !("bot_name" in args), args);
  s = await send("Larkfield Notes", "account.bot_name", { bot_name: "Saved name" });
  ok("the save call is not filled by the door: it carries what the Shell saves", s && s.args.bot_name === "Saved name", s);
  const sv = global.shellCatalog.brandSaves();
  ok("the brand part's save calls: the meetings account's default", sv.length === 1 && sv[0].connection === "vexa-meetings" && sv[0].call === "account.bot_name" && sv[0].arg === "bot_name", sv);
  ok("a save call is never a send's", global.shellCatalog.brandArg("vexa-meetings", "account.bot_name") === null);
  process.exit(fails ? 1 : 0);
})();
