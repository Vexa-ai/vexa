"use strict";
// node brain/packages/shell/tests/tooldoor_test.js · how the page runs a declared tool: POST /v1/tool with its name and arguments, under
// the page's cookie and with no token of its own; a 409 and a tool that refuses both throw, each told apart.
require("./compiled.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

(async () => {
  // the host's door: POST /v1/tool {name, args}, the cookie and never a bearer; a 409 or a refusing tool throws
  { const host = require("../ui/host.js"), sent = [];
    const say = (st, j) => Promise.resolve({ ok: st < 400, status: st, json: async () => j });
    let answer = [200, { content: [{ type: "text", text: "done" }] }];
    const hb = host.makeBrain((u, o) => { if (/^\/v1\/whoami/.test(u)) return say(200, { caller: "11111111-1111-4111-8111-111111111111" }); sent.push([u, o]); return say(answer[0], answer[1]) }, () => {}, null, null);
    await hb.tool("rename_card", { card: "c1" });
    ok("host: one POST /v1/tool with name and args, no Authorization", sent.length === 1 && sent[0][0] === "/v1/tool" && sent[0][1].method === "POST" && !sent[0][1].headers.Authorization
       && JSON.stringify(JSON.parse(sent[0][1].body)) === JSON.stringify({ name: "rename_card", args: { card: "c1" } }), sent);
    answer = [409, { error: "expect: text changed" }]; let err = null; try { await hb.tool("rename_card", {}) } catch (x) { err = x }
    ok("host: a 409 throws, stale", err && err.stale === true && err.status === 409, err && err.message);
    answer = [200, { isError: true, content: [{ type: "text", text: "refused" }] }]; err = null; try { await hb.tool("rename_card", {}) } catch (x) { err = x }
    ok("host: a tool that refused throws, its words kept", err && err.refused === true && err.message === "refused", err && err.message); }

  console.log(failed ? failed + " failed" : "tooldoor all passed"); process.exit(failed ? 1 : 0);
})().catch((x) => { console.error(x); process.exit(1) });
