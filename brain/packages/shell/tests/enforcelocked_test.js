// node brain/packages/shell/tests/enforcelocked_test.js · the Settings “Write rules” card when its read is refused:
// brain.settingState tells a 403 apart, and sidebar.js draws the card locked, with a press that signs in again, only for one of the
// operator group (/v1/who); anyone else sees no card. Test data only.
global.shellWhen = { day: function (v) { return String(v).slice(0, 10) } }; const host = require("../ui/host.js");
const fs = require("fs"), path = require("path");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const answer = (status, body) => () => Promise.resolve({ ok: status === 200, status, json: () => Promise.resolve(body) });
(async () => {
  let b = host.makeBrain(answer(403, { error: "only the operator reads a core setting", reason: "not_allowed" }), () => {});
  ok("a 403: {forbidden: true}", JSON.stringify(await b.settingState("write_rules_enforce")) === '{"forbidden":true}');
  b = host.makeBrain(answer(200, { key: "write_rules_enforce", value: ["agent"] }), () => {});
  const got = await b.settingState("write_rules_enforce");
  ok("a 200: the setting, as setting reads it", got && got.key === "write_rules_enforce" && got.value[0] === "agent", got);
  b = host.makeBrain(answer(200, { key: "other", value: [] }), () => {});
  ok("a 200 for another key: null", (await b.settingState("write_rules_enforce")) === null);
  b = host.makeBrain(answer(500, {}), () => {});
  ok("any other status: null (no card, as before)", (await b.settingState("write_rules_enforce")) === null);
  b = host.makeBrain(() => Promise.reject(new Error("offline")), () => {});
  ok("a failed fetch: null", (await b.settingState("write_rules_enforce")) === null);
  const src = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
  const lk = src.slice(src.indexOf("function locked()"), src.indexOf("(typeof brain.settingState"));
  ok("sidebar: a refusal draws the locked card", /if \(got && got\.forbidden === true\) return locked\(\);/.test(src));
  ok("sidebar: only for one of the operator group, never as proof of a step-up", /who\.in_operator_group !== true/.test(lk) && !/setSetting/.test(lk));
  ok("sidebar: its own id from whoami's caller, a UUID only", /w\.caller/.test(lk) && /\[0-9a-f\]\{8\}-/.test(lk));
  ok("sidebar: the switches drawn disabled", /b\.disabled = true/.test(lk));
  ok("sidebar: the press is a top-level link to the step-up, back to a same-origin path", /"\/api\/auth\/signin\/google\?elevate=1&callbackUrl=" \+ back/.test(lk) && /encodeURIComponent\(String\(loc\.pathname\) \+ String\(loc\.search\)\)/.test(lk));
  console.log(fails ? fails + " failed" : "enforcelocked all passed"); process.exit(fails ? 1 : 0);
})();
