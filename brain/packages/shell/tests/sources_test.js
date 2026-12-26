/* node brain/packages/shell/tests/sources_test.js · the sources page and the runs strip (where each number comes from,
 * and whether the runs work), worked out from what the brain holds and never stored:
 *   view.reads: each row a source; its readers' run facts say when it was last read, the rows that read wrote, ok / failed /
 *     late (older than its schedule, 1×); a source no reader reads says so; reads not looked through whole: Can't check.
 *   view.summary: a count a stage named over a Flow list, each a link to its tab; a stage with stall hours counts apart those
 *     not changed within them (stuck), said right after it.
 * Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const S = require("../ui/statements.js");
const host = require("../ui/host.js");
const { execFileSync } = require("child_process");
const path = require("path");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }

const NOW = Date.parse("2026-12-12T12:00:00Z"), H = 3600e3;
const iso = (h) => new Date(NOW - h * H).toISOString();
// automations: a daily reader of "accounts" (two of them), an hourly reader of "mail", one with no schedule reading "calendar",
// and one that reads nothing outside
const AUTOS = [
  { id: "a1", body: { kind: "Automation", trigger: { every: 86400 }, steps: [{ connection: "accounts", call: "weeks.list" }] } },
  { id: "a2", body: { kind: "Automation", trigger: { every: 86400, retry: 3600 }, steps: [{ connection: "accounts", call: "bots.list" }] } },
  { id: "a3", body: JSON.stringify({ kind: "Automation", trigger: { every: 3600 }, steps: [{ connection: "mail", call: "list" }] }) },
  { id: "a4", body: { kind: "Automation", steps: [{ connection: "calendar", call: "events" }] } },
  { id: "a5", body: { kind: "Automation", steps: [{ do: "edit" }] } },
];
function brainOf(runs, opts) {
  opts = opts || {};
  const asked = { find: 0, facts: [] };
  return { asked: asked,
    find: async function (q) { asked.find++;
      if (opts.pages) return { results: AUTOS.slice(0, 1), cursor: "more" };   // never ends: more than it looks through
      return { results: AUTOS } },
    factsOf: async function (ids, kinds) { asked.facts.push([ids.slice().sort(), kinds]); return runs.filter((f) => ids.indexOf(f.id) >= 0) } };
}
const run = (id, h, more) => ({ id: id, at: iso(h), body: Object.assign({ kind: "run", started: iso(h + 0.01), ended: iso(h), ok: true, writes: 10 }, more || {}) });

(async function () {
  // readsOf
  let b = brainOf([run("a1", 30), run("a1", 5, { writes: 7 }), run("a2", 6, { writes: 40 }), run("a3", 0.5, { ok: false, error: "rate_limited", writes: 0 }), run("a4", 400)]);
  let r = await S.readsOf(b, ["accounts", "mail", "calendar", "unread"], NOW);
  ok("one look through the automations, one read of their run facts for all sources, one look for the Connections of those no reader holds (unread: a hook may push it)", b.asked.find === 2 && b.asked.facts.length === 1
     && JSON.stringify(b.asked.facts[0]) === JSON.stringify([["a1", "a2", "a3", "a4"], ["run"]]), b.asked);
  ok("a source read by two: the oldest of their last runs, rows added", r.accounts.at === NOW - 6 * H && r.accounts.rows === 47 && r.accounts.ok && !r.accounts.stale && r.accounts.runs === 2, r.accounts);
  ok("a failed last run: not ok, its reason word", r.mail.ok === false && r.mail.error === "rate_limited", r.mail);
  ok("no schedule: never late", r.calendar.ok && r.calendar.stale === false, r.calendar);
  ok("a source no automation reads is left out", !("unread" in r), Object.keys(r));

  b = brainOf([run("a1", 26), run("a2", 25)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("a daily read 25 hours old: late (past its schedule, 1×)", r.accounts.stale === true && r.accounts.ok, r.accounts);
  b = brainOf([run("a1", 23), run("a2", 23)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("23 hours: not yet late", r.accounts.stale === false, r.accounts);

  b = brainOf([run("a1", 2)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("one of its readers never ran: no time, not yet read, and not a failure", r.accounts.at === null && r.accounts.never === true && r.accounts.ok === true, r.accounts);

  // only automations that run count: one filed in no collection (a draft) is no reader
  b = brainOf([run("a1", 2)]); b.filedIn = async (id) => (id === "a2" ? [] : ["setup"]);
  r = await S.readsOf(b, ["accounts", "mail"], NOW);
  ok("a draft reader (filed nowhere) is left out: the source is read by its running one alone", r.accounts.never === false && r.accounts.at === NOW - 2 * H && r.accounts.runs === 1, r.accounts);
  b = brainOf([]); b.filedIn = async () => [];
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("only drafts read it: no reader at all", !("accounts" in r), r);
  b = brainOf([run("a1", 2)]); b.filedIn = async (id) => (id === "a2" ? [] : ["setup"]);
  ok("lastRead: a draft reader is left out too", (await S.lastRead(b, { source: "accounts" })).at === NOW - 2 * H);
  b = brainOf([run("a1", 2)]); b.filedIn = async () => { throw new Error("down") };
  ok("a filing that can't be read keeps the reader (never hides one)", (await S.readsOf(b, ["accounts"], NOW)).accounts.never === true);
  // a run that looked and found nothing due (items 0, no item) is idle: alive, not a read
  const idle = (id, h) => ({ id: id, at: iso(h), body: { kind: "run", state: "done", ok: true, items: 0, wrote: 0 } });
  b = brainOf([run("a1", 30, { wrote: 5 }), run("a2", 30, { wrote: 2 }), idle("a1", 1), idle("a2", 0.5)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("idle: every reader's newest run found nothing; the last read stays the last real one, its rows", r.accounts.idle === true && r.accounts.at === NOW - 30 * H && r.accounts.rows === 7 && r.accounts.ok, r.accounts);
  ok("idle runs keep it from late (the readers are running)", r.accounts.stale === false, r.accounts);
  // a failure an idle run followed is over
  b = brainOf([run("a3", 120, { ok: false, error: "walk_failed", writes: 0 }), idle("a3", 1)]);
  r = await S.readsOf(b, ["mail"], NOW);
  ok("a failed run, then a newer good idle run of the same reader: ok, no failure word", r.mail.ok === true && r.mail.error === null && r.mail.idle === true, r.mail);
  b = brainOf([idle("a3", 5), run("a3", 1, { ok: false, error: "walk_failed", writes: 0 })]);
  r = await S.readsOf(b, ["mail"], NOW);
  ok("an idle run older than the failure clears nothing", r.mail.ok === false && r.mail.error === "walk_failed", r.mail);
  // a reader run only by an event never pins the last read
  { const hookAuto = { id: "a9", body: { kind: "Automation", trigger: { on: "grant.connected" }, steps: [{ connection: "accounts", call: "grant.sync" }] } };
    AUTOS.push(hookAuto);
    b = brainOf([run("a1", 3), run("a2", 2), run("a9", 120)]);
    r = await S.readsOf(b, ["accounts"], NOW);
    ok("an event-only reader is left out of the last read: the oldest of the scheduled readers'", r.accounts.at === NOW - 3 * H && r.accounts.runs === 3, r.accounts);
    ok("and never makes it late", r.accounts.stale === false, r.accounts);
    AUTOS.pop(); }
  b = brainOf([run("a1", 30), idle("a1", 1), run("a2", 2)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("one reader read since: not idle", r.accounts.idle === false, r.accounts);
  b = brainOf([idle("a1", 1), idle("a2", 1)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("only ever idle: no read time, not never, idle", r.accounts.at === null && r.accounts.never === false && r.accounts.idle === true, r.accounts);
  b = brainOf([run("a1", 2, { wrote: 9, writes: 3 })]);
  ok("rows: wrote, the nodes a run applied", (await S.readsOf(b, ["accounts"], NOW)).accounts.rows === 9);
  ok("automations are asked 500 at a time", await (async () => { let lim; const bb = brainOf([]); const f = bb.find; bb.find = async (q) => { lim = q.lim; return f(q) }; await S.readsOf(bb, ["accounts"], NOW); return lim })() === 500);

  // more than 50 readers: factsOf keeps 50 a call, so they are asked 50 at a time
  { const many = Array.from({ length: 120 }, (_, i) => ({ id: "m" + i, body: { kind: "Automation", trigger: { every: 86400 }, steps: [{ connection: "big", call: "list" }] } }));
    const calls = [];
    const mb = { find: async () => ({ results: many }),
                 factsOf: async (ids) => { calls.push(ids.length); return ids.slice(0, 50).map((id) => run(id, 2)) } };
    const rm = await S.readsOf(mb, ["big"], NOW);
    ok("120 readers: asked in three calls of at most 50, every one heard; all ok", calls.join() === "50,50,20" && rm.big.ok && !rm.big.never && rm.big.rows === 1200, [calls, rm.big]);
    const lr = await S.lastRead(mb, { source: "big" });
    ok("lastRead too: in calls of at most 50, and read", calls.slice(3).every((n) => n <= 50) && typeof lr.at === "number", [calls, lr]); }

  b = brainOf([{ id: "a1", at: iso(3), body: { kind: "run", state: "done", ended: iso(3) } }, run("a2", 4)]);
  r = await S.readsOf(b, ["accounts"], NOW);
  ok("a run from before ok was written: done stands for ok; no writes: no rows from it", r.accounts.ok && r.accounts.rows === 10 && r.accounts.at === NOW - 4 * H, r.accounts);

  r = await S.readsOf(brainOf([], { pages: true }), ["accounts"], NOW);
  ok("more automations than it looks through: null, never a partial answer", r === null, r);
  r = await S.readsOf({ find: async () => { throw new Error("down") }, factsOf: async () => [] }, ["accounts"], NOW);
  ok("a read that fails: null", r === null, r);
  ok("no sources: nothing asked", JSON.stringify(await S.readsOf(brainOf([]), [], NOW)) === "{}");

  // readRow: the three columns in the view's words
  const VIEW = { reads: { source: "name", at: "Last read", rows: "Rows", read: "Read", ok: "OK", failed: "Failed", stale: "Late", never: "Not read yet", none: "Not read", unknown: "Can't check" } };
  const rv = host.readsSpec(VIEW), rec = (name) => ({ id: "c-" + name, body: JSON.stringify({ kind: "Connection", name: name }) });
  ok("readsSpec: a whole view is taken, one missing a word is not", rv && host.readsSpec({ reads: Object.assign({}, VIEW.reads, { none: "" }) }) === null);
  const reads = { accounts: { at: NOW - 6 * H, ok: true, error: null, rows: 47, stale: false }, mail: { at: NOW - 1800e3, ok: false, error: "rate_limited", rows: 0, stale: false },
                  old: { at: NOW - 50 * H, ok: true, error: null, rows: 3, stale: true } };
  ok("before the reads came: nothing filled", host.readRow(rv, rec("accounts"), undefined) === null);
  let x = host.readRow(rv, rec("accounts"), reads);
  ok("read well: its time, its rows, OK, no tone", x.shell_read_at === new Date(NOW - 6 * H).toISOString() && x.shell_read_rows === 47 && x.shell_read === "OK" && !x.shell_tone, x);
  x = host.readRow(rv, rec("mail"), reads);
  ok("failed: red, with the reason word", x.shell_read === "Failed · rate_limited" && x.shell_tone === "bad" && x.shell_tone_on === "shell_read", x);
  x = host.readRow(rv, rec("old"), reads);
  ok("late: amber", x.shell_read === "Late" && x.shell_tone === "warn", x);
  ok("no reader: Not read", host.readRow(rv, rec("unread"), reads).shell_read === "Not read");
  x = host.readRow(rv, rec("fresh"), { fresh: { at: null, ok: true, never: true, error: null, rows: null, stale: false } });
  ok("a reader not run yet: Not read yet, no red", x.shell_read === "Not read yet" && !x.shell_tone, x);
  ok("no time or rows: those cells are left out, never undefined (the frame refuses a page with one)", !("shell_read_at" in x) && !("shell_read_rows" in x), x);
  x = host.readRow(Object.assign({}, rv, { idle: "Idle" }), rec("accounts"), { accounts: { at: NOW - 30 * H, ok: true, idle: true, error: null, rows: 7, stale: false } });
  ok("idle: the view's idle word, no tone", x.shell_read === "Idle" && !x.shell_tone, x);
  ok("idle, a view without the word: OK", host.readRow(rv, rec("accounts"), { accounts: { at: NOW - 30 * H, ok: true, idle: true, error: null, rows: 7, stale: false } }).shell_read === "OK");
  ok("not looked through whole: Can't check on every row", host.readRow(rv, rec("accounts"), null).shell_read === "Can't check" && host.readRow(rv, rec("accounts"), false).shell_read === "Can't check");

  // summary: working · stuck · waiting
  const FLOW = { field: "stage", stages: { waiting: { kind: "active", start: true }, claimed: { kind: "active", stall: 1 }, done: { kind: "final" }, failed: { kind: "final" } } };
  const SUM = { summary: { stages: { claimed: "working", waiting: "waiting" }, stuck: "stuck" } };
  const sm = host.summarySpec(SUM, FLOW);
  ok("summarySpec: the stages the Flow has, in the view's order", sm && sm.names.join() === "claimed,waiting" && sm.stuck === "stuck", sm);
  ok("summarySpec: a stage not on the Flow is dropped; none left: no strip", host.summarySpec({ summary: { stages: { gone: "x" } } }, FLOW) === null);
  const recs = (n, h) => Array.from({ length: n }, (_, i) => ({ id: "j" + h + i, at: iso(h) }));
  const pages = { claimed: { recs: recs(2, 0.2).concat(recs(1, 3)), cursor: null }, waiting: { recs: recs(5, 10), cursor: "next" } };
  const asked = [];
  const jb = { ofType: async (kind, cursor, sort, stage) => { asked.push([kind, stage]); return pages[stage] } };
  const strip = await host.summaryOf(jb, "AgentJob", FLOW, sm, NOW);
  ok("one read a stage named", JSON.stringify(asked) === JSON.stringify([["AgentJob", "claimed"], ["AgentJob", "waiting"]]), asked);
  const said = strip && strip.c === "strip" ? strip.p.items.map((i) => i.count + " " + i.label).join(" · ") : null;
  ok("working · stuck · waiting, stuck right after the stage that stalls; more than a page ends in +", said === "2 working · 1 stuck · 5+ waiting", said);
  ok("each stage a link to its tab; stuck red, with no link", /st=claimed/.test(strip.p.items[0].href) && strip.p.items[1].tone === "bad" && !strip.p.items[1].href && /st=waiting/.test(strip.p.items[2].href), strip.p.items);
  const calm = await host.summaryOf({ ofType: async (k, c, s, st) => ({ recs: st === "claimed" ? recs(1, 0.1) : [], cursor: null }) }, "AgentJob", FLOW, sm, NOW);
  ok("none stuck: 0, no tone", calm.p.items[1].count === "0" && !("tone" in calm.p.items[1]), calm.p.items);
  ok("a stage that cannot be read: no strip at all", await host.summaryOf({ ofType: async () => { throw new Error("x") } }, "AgentJob", FLOW, sm, NOW) === null);

  // the list page holds the strip right over its table
  const pg = host.listPage("Job runs", [], { columns: [{ key: "title", label: "Title", as: "ref" }] }, null, null, null, null, null, null, "AgentJob", null, strip);
  const kids = pg.page.kids.map((k) => k.c);
  ok("listPage: the strip, then the table", kids.join() === "strip,table", kids);

  // load.py: the two view keys and what they hold
  const BRAIN = path.resolve(__dirname, "../../../installer");
  const py = execFileSync("python3", ["-c", [
    "import sys, json; sys.path.insert(0, 'pkg/tests')",
    "from where import PACKAGES, SAMPLES",
    "from pkg.disk import from_disk",
    "from pkg.compiler import compile_package",
    "base = from_disk(PACKAGES, SAMPLES)",
    "def swap(name, old, new):",
    "    def f(n):",
    "        fs = base(n)",
    "        if n != name or fs is None: return fs",
    "        fs = dict(fs); text = lambda k: fs[k].decode() if isinstance(fs[k], bytes) else fs[k]",
    "        at = [k for k in sorted(fs) if k.endswith('.py') and old in text(k)]",
    "        assert at, old",
    "        fs[at[0]] = text(at[0]).replace(old, new).encode()",
    "        return fs",
    "    return f",
    "out = {}",
    "for nm, (name, old, new) in {'jobs': ('jobs', '', ''),",
    "                       'stuck not a word': ('jobs', '\"stuck\": \"stuck\"}', '\"stuck\": 3}'),",
    "                       'stages not a dict': ('jobs', '\"stages\": {\"claimed\": \"working\", \"waiting\": \"waiting\"}', '\"stages\": []'),",
    "                       'connections': ('connections', '', ''),",
    "                       'reads missing a word': ('connections', '\"none\": \"Not read\", ', ''),",
    "                       'reads source not a field': ('connections', '\"source\": \"name\"', '\"source\": \"Name!\"')}.items():",
    "    try: compile_package(swap(name, old, new), name); out[nm] = 'built'",
    "    except Exception as e: out[nm] = 'refused: ' + str(e)[:120]",
    "print(json.dumps(out))"].join("\n")], { cwd: BRAIN }).toString();
  const got = JSON.parse(py), noConnections = /no package connections/.test(got.connections);
  ok("load.py: Job runs' summary builds", got.jobs === "built", got);
  ok("load.py: a summary of the wrong shape is refused", ["stuck not a word", "stages not a dict"].every((k) => /^refused/.test(got[k])), got);
  // a package not in this tree is not shown: said as skipped, never counted as ok
  if (noConnections) console.log("skip load.py: Connections' reads, and reads of the wrong shape: that package is not in this tree, so this is not shown");
  else {
    ok("load.py: Connections' reads build", got.connections === "built", got);
    ok("load.py: reads of the wrong shape are refused", ["reads missing a word", "reads source not a field"].every((k) => /^refused/.test(got[k])), got);
  }

  console.log(failed ? failed + " failed" : "all passed");
  process.exit(failed ? 1 : 0);
})();
