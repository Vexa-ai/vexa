/* node brain/packages/shell/tests/live_test.js · a list's live rows (an Entry's view.live) keep to their state's limit:
 *   view.live.within {state: seconds} and from [time fields], the newest wins. Past it, or with no time to tell, a call is not
 *   live: it leaves the Live strip and its state reads “No word since <time>”, grey. A state with no limit is live as before.
 * Test data only. */
const { SENTENCES } = (function () { const c = require("./compiled.js"); return { SENTENCES: c.WORDS.sentences } })();
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const ago = (s) => new Date(Date.now() - s * 1000).toISOString();
const LIVE = { field: "status", among: ["requested", "joining", "awaiting_admission", "active"],
               within: { active: 14400, requested: 1800, joining: 1800, awaiting_admission: 1800 }, from: ["status_at", "started_at", "requested_at"] };
const VIEW = { live: LIVE, labels: { status: { active: "Active" } } };
const row = (body) => host.tableRow({ id: "m-1", rev: 1, body: JSON.stringify(body) }, "Meeting", {}, ["title", "status"], VIEW);

let r = row({ title: "Now", status: "active", started_at: ago(3600) });
ok("active an hour ago: live, and the call going on", r.shell_live === "on" && r.shell_now === "on" && !r.shell_quiet, r);

r = row({ title: "Old call", status: "active", started_at: ago(15 * 86400) });
ok("active 15 days ago: not live", r.shell_live !== "on" && r.shell_now !== "on", r);
ok("its state says when it last had word, marked to draw grey", r.shell_quiet === "status" && /^No word since /.test(r.status) && r.status.indexOf("{when}") < 0, r);

r = row({ title: "Old start, new word", status: "active", started_at: ago(15 * 86400), status_at: ago(600) });
ok("the newest of its times wins: a fresh status_at keeps it live", r.shell_live === "on" && !r.shell_quiet, r);

r = row({ title: "Stuck", status: "joining", requested_at: ago(3600) });
ok("joining for an hour, past its 30 minutes: not live", r.shell_live !== "on" && r.shell_quiet === "status", r);

r = row({ title: "No time", status: "active" });
ok("no time to tell: not live, “No word yet”", r.shell_live !== "on" && r.status === SENTENCES.no_word, r);

r = row({ title: "Bad time", status: "active", started_at: "soon" });
ok("a time that does not parse counts as none", r.shell_live !== "on" && r.status === SENTENCES.no_word, r);

r = host.tableRow({ id: "m-2", rev: 1, body: JSON.stringify({ title: "Old view", status: "active", started_at: ago(15 * 86400) }) }, "Meeting", {}, ["title", "status"],
                  { live: { field: "status", among: ["requested", "active"] } });
ok("a view with no within: live as the state says, as before", r.shell_live === "on" && !r.shell_quiet, r);

r = row({ title: "Done", status: "completed", started_at: ago(15 * 86400) });
ok("a state not among the live ones: neither live nor quiet", r.shell_live !== "on" && !r.shell_quiet && r.status === "completed", r);

ok("liveIn: the strip's own test agrees", host.liveIn(LIVE, { status: "active", started_at: ago(60) }) === true
   && host.liveIn(LIVE, { status: "active", started_at: ago(5 * 3600) }) === false, null);

const ahead = (s) => new Date(Date.now() + s * 1000).toISOString();
r = row({ title: "Ahead", status: "active", started_at: ahead(86400) });
ok("a time ahead is no word yet: not live until it comes", r.shell_live !== "on" && r.status === SENTENCES.no_word, r);
r = row({ title: "Ahead and old", status: "active", started_at: ago(15 * 86400), status_at: ahead(600) });
ok("a time ahead never stands in for word: the old one says since when", r.shell_live !== "on" && /^No word since /.test(r.status), r);

const W = host.liveWhere(LIVE), sw = JSON.stringify(W);
ok("the live find keeps each limit on the server: one branch a limited state, its times past_within", W.any.length === 4
   && W.any.every((b) => b.all && b.all[1].any.length === 3 && b.all[1].any.every((x) => x.op === "past_within"))
   && W.any[0].all[1].any[0].value === 1800 && W.any[3].all[1].any[0].value === 14400, sw);
const W2 = host.liveWhere({ field: "status", among: ["requested", "active"], within: { active: 600 }, from: ["started_at"] });
ok("a state with no limit is one plain branch, as before", JSON.stringify(W2.any[0]) === JSON.stringify({ path: "record.status", op: "in", value: ["requested"] }) && W2.any.length === 2, JSON.stringify(W2));
ok("a limit with no time field: that state is never asked for", host.liveWhere({ field: "status", among: ["active"], within: { active: 600 } }) === null, null);
ok("a from field that is not a name is left out of the find", JSON.stringify(host.liveWhere({ field: "status", among: ["active"], within: { active: 60 }, from: ["x.y", "started_at"] })).indexOf("x.y") < 0, null);

const page = (body) => host.withWords({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "x" }, kids: [] } }, { list_view: VIEW }, body).page.p;
ok("its page: a call gone quiet says so (no bar, no Live)", /^No word since /.test(page({ status: "active", started_at: ago(15 * 86400) }).quiet || ""), null);
ok("its page: a call with recent word has no quiet line", !("quiet" in page({ status: "active", started_at: ago(60) })), null);

console.log(failed ? "live FAILED " + failed : "live all ok");
process.exit(failed ? 1 : 0);
