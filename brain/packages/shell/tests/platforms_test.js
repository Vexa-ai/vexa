/* node brain/packages/shell/tests/platforms_test.js · the meeting services come from one table, that of a Platforms package
 * (installed:platforms .declares.platforms), read only from the operator's vouched record: every host in it is recognised, a host
 * not in it is not, and with no table the Shell lists none and recognises no link. */
const { WORDS } = require("./compiled.js");
const C = require("../ui/compose.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

// the record an install of such a package writes, its table given here
const INSTALLED = { kind: "Installed", package: "Platforms", version: "1.0.0", declares: { platforms: { platforms: [
  { key: "google_meet", label: "Google Meet", short: "Meet", hosts: ["meet.google.com"], passcode: false },
  { key: "zoom", label: "Zoom", short: "Zoom", hosts: ["zoom.us", "zoom.com", "zoomgov.com", "zoomgov.us"], passcode: true },
  { key: "teams", label: "Microsoft Teams", short: "Teams", hosts: ["teams.microsoft.com", "teams.live.com", "teams.microsoft.us", "teams.live.us"], aliases: ["ms_teams"], passcode: true },
  { key: "jitsi", label: "Jitsi", short: "Jitsi", hosts: ["meet.jit.si"], passcode: false }],
  other: { key: "other", label: "Other call", short: "Call" } } } };
const TABLE = INSTALLED.declares.platforms, OP = "op-1";
const W = WORDS.sentences;

function brainWith(record) {
  return { operator: () => Promise.resolve(OP), byKey: (k) => Promise.resolve(k === "installed:platforms" ? record : null) };
}

(async () => {
  // reading: only the operator's vouched Installed record counts
  const mine = { id: "i1", by: OP, vouched: true, body: JSON.stringify(INSTALLED) };
  ok("the table is read from installed:platforms when the operator wrote it", JSON.stringify(await C.platformsOf(brainWith(mine))) === JSON.stringify(TABLE));
  ok("a record body as an object reads the same", JSON.stringify(await C.platformsOf(brainWith(Object.assign({}, mine, { body: INSTALLED })))) === JSON.stringify(TABLE));
  ok("not vouched: no table", (await C.platformsOf(brainWith(Object.assign({}, mine, { vouched: false })))) === null);
  ok("written by someone else: no table", (await C.platformsOf(brainWith(Object.assign({}, mine, { by: "someone" })))) === null);
  ok("Platforms not installed: no table", (await C.platformsOf(brainWith(null))) === null);
  ok("a read that fails: no table", (await C.platformsOf({ operator: () => Promise.resolve(OP), byKey: () => Promise.reject(new Error("x")) })) === null);
  ok("an Installed record with no declares: no table",
     (await C.platformsOf(brainWith(Object.assign({}, mine, { body: JSON.stringify({ kind: "Installed", package: "Platforms" }) })))) === null);

  // recognising: every host in the table, a subdomain of one, never a host it does not list
  const hosts = [];
  TABLE.platforms.forEach((p) => p.hosts.forEach((h) => hosts.push([h, p])));
  ok("the table lists hosts", hosts.length >= 10, hosts.length);
  hosts.forEach(([h, p]) => {
    const got = C.platformOf(TABLE, "https://" + h + "/abc-defg-hij");
    ok("recognised: " + h + " -> " + C.platformWord(p), got === p && C.platformWord(got) === (p.short || p.label), got && got.key);
  });
  ok("a subdomain of a host is that service (us02web.zoom.us)", (C.platformOf(TABLE, "https://us02web.zoom.us/j/123?pwd=x") || {}).key === "zoom");
  ok("a link without its scheme is still that service", (C.platformOf(TABLE, "meet.google.com/abc-defg-hij") || {}).key === "google_meet");
  ok("a host only ending in one is not (myzoom.us)", C.platformOf(TABLE, "https://myzoom.us/j/1") === null);
  ok("a host not in the table is not recognised (webex.com)", C.platformOf(TABLE, "https://larkfield.webex.com/meet/x") === null);
  ok("a host alone, with no path, is not a call", C.platformOf(TABLE, "https://meet.google.com") === null);
  ok("Jitsi is recognised because the table lists it", (C.platformOf(TABLE, "https://meet.jit.si/Room") || {}).key === "jitsi");
  ok("Teams shows its short label", C.platformWord(TABLE.platforms.find((p) => p.key === "teams")) === "Teams");

  // no table: no list and no link recognised
  ok("no table: no link is recognised", hosts.every(([h]) => C.platformOf(null, "https://" + h + "/x") === null));
  ok("no table: no list", C.platformList(null, "or") === "");
  ok("no table: the Start box's hint names no service", C.withPlatforms(W.start_hint, null, W.platforms_or) === "");
  const lede = C.withPlatforms(W.dev_lede, null, W.platforms_or);
  ok("no table: the Developer lede names no service and leaves no gap", lede.indexOf("{") < 0 && lede.indexOf("  ") < 0
     && TABLE.platforms.every((p) => lede.indexOf(p.label) < 0 && lede.indexOf(p.short) < 0), lede);

  // the words are templates: filled from the table, in its order
  const list = TABLE.platforms.map((p) => p.short || p.label);
  const want = list.slice(0, -1).join(", ") + " " + W.platforms_or + " " + list[list.length - 1];
  ok("the Start box's hint is the table's services", C.withPlatforms(W.start_hint, TABLE, W.platforms_or) === want, C.withPlatforms(W.start_hint, TABLE, W.platforms_or));
  ok("the Developer lede names the table's services", C.withPlatforms(W.dev_lede, TABLE, W.platforms_or).indexOf(" " + want + " ") > 0);
  ok("the compiled words name no service of their own", TABLE.platforms.every((p) => [W.start_hint, W.dev_lede].every((s) => s.indexOf(p.label) < 0 && s.indexOf(p.short) < 0)));

  console.log(failed ? failed + " failed" : "platforms: all passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.log("FAIL harness: " + (e && e.stack)); process.exit(1); });
