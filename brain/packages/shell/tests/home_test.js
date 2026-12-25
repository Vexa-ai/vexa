/* node brain/packages/shell/tests/home_test.js · an Entry's home (pkg view.home, list_view.home): its blocks in order, as the
 *   person looking. No package kind or word in the Shell; the person's own reads only; a partial tally says “N+”; a block type the
 *   Shell does not know is skipped; a refused read draws empty and the rest still draws. Test data only. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");
const fs = require("fs"), path = require("path");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const L = shellWords().LABELS, MISS = shellWords().MISSING;

// a brain as the person looking: every read through v1 or find, logged; nothing else is offered
function fakeBrain(answers) {
  const asked = [];
  return {
    asked,
    v1: (p) => { asked.push(p); const k = Object.keys(answers.v1 || {}).find((x) => p.indexOf(x) === 0); return k ? answers.v1[k](p) : Promise.resolve(null) },
    find: (a) => { asked.push("find " + JSON.stringify(a)); const f = (answers.find || {})[a.kind]; return f ? f(a) : Promise.resolve({ results: [] }) },
    byKey: () => Promise.resolve(null),
    operator: () => Promise.resolve("op"),
  };
}
const E = { label: "Things", kind: "Thing" };
const rej = () => Promise.reject(Object.assign(new Error("400"), { status: 400 }));

(async () => {
  ok("tallyCount: the buckets' n added up", host.tallyCount({ buckets: [{ n: 3 }, { n: 4 }], partial: false }) === "7");
  ok("tallyCount: partial says N+, never an exact N", host.tallyCount({ buckets: [{ n: 500 }], partial: true }) === "500+");
  ok("tallyCount: no buckets or a non-number: no count", host.tallyCount(null) === null && host.tallyCount({ buckets: [{ n: "x" }] }) === null);

  const home = [
    { type: "head", title: "Things", ref: "What the package says it is", counts: [{ label: "Things", kind: "Thing" }, { label: "Open", kind: "Thing", where: { all: [{ path: "record.state", op: "eq", value: "open" }] } }] },
    { type: "ask", kind: "Thing", placeholder: "Search" },
    { type: "dial", kind: "Thing" },
    { type: "cards", kind: "Thing", title: "Start here", lim: 6, where: { all: [{ path: "record.lead", op: "exists" }] } },
    { type: "recent", kind: "Other", lim: 5, title: "Lately" },
    { type: "rows", kind: "Thing", title: "All of them", lim: 50 },
    { type: "rows", kind: "Thing", title: "Too many", lim: 99 },
  ];
  const b = fakeBrain({
    v1: { "/tally?kind=Thing&where=": () => Promise.resolve({ buckets: [{ n: 2 }], partial: false }), "/tally?kind=Thing": () => Promise.resolve({ buckets: [{ n: 120 }], partial: true }) },
    find: { Thing: (a) => Promise.resolve({ results: [{ id: "11111111-1111-4111-8111-111111111111", body: { name: "First thing" } }] }), Other: rej },
  });
  const pg = await host.homePage(b, E, "Thing", home);
  const fp = pg.page.p, kids = pg.page.kids;
  ok("head: its title and ref are the page's title and lede", fp.title === "Things" && fp.lede === "What the package says it is", fp);
  const strip = kids[0];
  ok("head: a strip of its counts, in order, the partial one ending in +", strip.c === "strip" && strip.p.items[0].count === "120+" && strip.p.items[1].count === "2" && strip.p.items[1].label === "Open", strip);
  ok("counts: GET /v1/tally with the package's kind and where, unchanged", b.asked.indexOf("/tally?kind=Thing") >= 0
     && b.asked.some((p) => p.indexOf("/tally?kind=Thing&where=") === 0 && JSON.parse(decodeURIComponent(p.split("&where=")[1])).all[0].value === "open"), b.asked);
  const secs = kids.filter((k) => k.c === "section");
  ok("a block the catalog refuses (an unknown type, lim over 50) is one quiet line each, in its place; ask draws nothing yet", kids.filter((k) => k.c === "shell_cant").length === 2 && kids[1].c === "shell_cant", kids.map((k) => k.c));
  ok("the rest in order", secs.length === 4 && secs[0].p.title === "Start here" && secs[1].p.title === "Lately" && secs[2].p.title === "All of them", secs.map((s) => s.p.title));
  ok("cards: a refs card each, the record's own name, linked by its key", secs[0].kids[0].p.look === "cards" && secs[0].kids[0].p.items[0].name === "First thing" && secs[0].kids[0].p.items[0].key === "11111111-1111-4111-8111-111111111111");
  ok("a refused read draws empty with the Shell's word; the page still draws", secs[1].kids[0].p.items.length === 0 && secs[1].kids[0].p.empty === L.none);
  ok("recent: newest first by at; lim at most 50", b.asked.some((p) => p.indexOf('find {"kind":"Other","lim":5,"order":"at","desc":true}') === 0) && b.asked.some((p) => p.indexOf('"lim":50') > 0), b.asked);
  ok("cards: the package's where passed to find unchanged", b.asked.some((p) => p.indexOf('"where":{"all":[{"path":"record.lead","op":"exists"}]}') > 0), b.asked);
  ok("Show all: the whole list one press away (?v=all)", secs[3].p.more === L.show_all && /\?t=Thing&v=all$/.test(secs[3].p.more_href), secs[3].p);
  ok("only the person's own reads: v1 and find, nothing else asked", b.asked.every((p) => p.indexOf("/tally?") === 0 || p.indexOf("find ") === 0), b.asked);

  const none = await host.homePage(fakeBrain({ v1: { "/tally": rej } }), E, "Thing", [{ type: "head", title: "Things", counts: [{ label: "Things", kind: "Thing" }] }]);
  ok("a refused count: the missing mark", none.page.p.title === "Things" && none.page.kids[0].p.items[0].count === MISS, none.page);
  const untitled = await host.homePage(fakeBrain({}), { label: "My things", kind: "Thing" }, "Thing", [{ type: "head", counts: [{ label: "Things", kind: "Thing" }] }]);
  ok("a head with no title misfits the catalog: one quiet line, the entry's label the page's title", untitled.page.p.title === "My things" && untitled.page.kids[0].c === "shell_cant", untitled.page);

  const bad = await host.homePage(fakeBrain({}), E, "Thing", [{ type: "cards", kind: "not a kind" }, "nonsense", null]);
  ok("no block at all is one quiet line each (never a blank page); a block whose kind is no Type name is skipped", bad.page.kids.filter((k) => k.c === "shell_cant").length === 2 && bad.page.kids.length === 3, bad.page.kids);
  { // a catalog that finds nothing (or none loaded) still never lets a null or plain-string block reach b.type
    const had = global.shellCatalog; global.shellCatalog = { misfit: () => null };
    let page = null, err = null; try { page = await host.homePage(fakeBrain({}), E, "Thing", [null, "nonsense", 7]) } catch (e) { err = e }
    global.shellCatalog = had;
    ok("with no catalog misfit, a null block is skipped, never thrown on", err === null && page && page.page, err && String(err));
  }
  const thrown = await host.homePage(Object.assign(fakeBrain({}), { v1: () => { throw new Error("boom") } }), E, "Thing", [{ type: "head", title: "Things", counts: [{ label: "Things", kind: "Thing" }] }]);
  ok("a block that throws while built is one quiet line; the page still draws", thrown.page.kids[0].c === "shell_cant" && thrown.page.c === "frame", thrown.page.kids);

  ok("route: ?v=all is the whole list, kept in its address", host.route("?t=Thing&v=all").all === true && host.href({ type: "Thing", all: true }).endsWith("?t=Thing&v=all"));
  ok("route: a plain visit has no all", host.route("?t=Thing").all === undefined);

  // the Shell names no package's kind or word for a home: the code reads only what pkg compiled
  const src = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8"), at = src.indexOf("var HOME_BLOCKS"), end = src.indexOf("function listPage(");
  const code = src.slice(at, end);
  ok("homePage names no package kind (Article, Space, Wiki, Meeting, Person, ActionPoint)", !/\b(Article|Space|Spaces|Wiki|Meeting|Person|ActionPoint|Category)\b/.test(code), code.match(/\b(Article|Space|Spaces|Wiki|Meeting|Person|ActionPoint|Category)\b/));

  // the home is the catalog's templates filled, never a tree the Shell builds by hand
  {
    const cat = require("../ui/catalog.js"), real = cat.fill, used = [];
    cat.fill = (n, v) => { used.push(n); return real(n, v) };
    const hb = fakeBrain({ v1: { "/tally": () => Promise.resolve({ buckets: [{ n: 2 }] }) }, find: { Thing: () => Promise.resolve({ results: [{ id: "a1", body: { kind: "Thing", name: "One" } }] }) } });
    const pg = await host.homePage(hb, E, "Thing", [{ type: "head", title: "Things", counts: [{ label: "Things", kind: "Thing" }] }, { type: "cards", kind: "Thing", title: "C" }, { type: "rows", kind: "Thing" }]);
    ok("templates: filled from page.home, head.counts, section.cards, section.rows and show_all", ["page.home", "head.counts", "section.cards", "section.rows", "show_all"].every((n) => used.includes(n)), used);
    ok("templates: a section with no title takes the page's, bare (its look hole)", pg.page.kids.some((k) => k.c === "section" && k.p.look === "bare" && k.kids.length === 1), pg.page.kids);
    ok("templates: a hole with no value is left out (no lede, no command)", !("lede" in pg.page.p) && !pg.page.kids.some((k) => k.c === "command"), pg.page);
    const pp = await host.homePage(hb, E, "Thing", [{ type: "cards", kind: "Thing", title: "C", cover: "tone", clamp: "line=2", names: "plain" }, { type: "recent", kind: "Thing", title: "R", lim: 5, group_by: "day" }, { type: "rows", kind: "Thing", title: "Bad", cover: "red" }]);
    const rp = pp.page.kids.filter((k) => k.c === "section" && k.kids.length).map((k) => k.kids[0].p);
    ok("props: a block's drawing props reach its refs through the template's holes", rp[0].cover === "tone" && rp[0].clamp === "line=2" && rp[0].names === "plain" && rp[1].group_by === "day", rp);
    ok("props: an unset prop is left out", !("cover" in rp[1]) && !("clamp" in rp[1]) && !("group_by" in rp[0]), rp);
    ok("props: a value outside them makes its block the one quiet line (the catalog's check), the rest draws", pp.page.kids.some((k) => k.c === "shell_cant") && rp.length === 2, pp.page.kids.map((k) => k.c));
    const gb = fakeBrain({ find: { Thing: () => Promise.resolve({ results: [
      { id: "b1", at: "2026-12-16T23:00:00Z", body: { kind: "Thing", name: "Later edit, held 14th", started_at: "2026-12-14T09:00:00Z" } },
      { id: "b2", at: "2026-12-16T22:00:00Z", body: { kind: "Thing", name: "Held 5 Jan", started_at: "2027-01-05T15:00:00Z" } },
      { id: "b3", at: "2026-12-16T21:00:00Z", body: { kind: "Thing", name: "Held 16th", started_at: "2026-12-16T18:14:00Z" } }] }) } });
    const gp = await host.homePage(gb, E, "Thing", [{ type: "recent", kind: "Thing", title: "Calls", lim: 5, sub: "started_at", group_by: "day" }]);
    const gi = gp.page.kids.filter((k) => k.c === "section" && k.kids.length)[0].kids[0].p.items;
    ok("props: group_by day takes the block's time field (sub: started_at), not the edit", gi.map((x) => x.day).join() === "2027-01-05T15:00:00Z,2026-12-16T18:14:00Z,2026-12-14T09:00:00Z", gi);
    ok("props: ... and the rows come in its order, latest first", gi.map((x) => x.key).join() === "b2,b3,b1", gi.map((x) => x.key));
    const cb = fakeBrain({ find: { Thing: () => Promise.resolve({ results: [
      { id: "c1", at: "2026-12-16T23:00:00Z", body: { kind: "Thing", name: "Launch", icon: "rocket", members: [{ key: "k1", name: "A" }, { key: "k2", name: "B" }] } },
      { id: "c2", at: "2026-12-16T22:00:00Z", body: { kind: "Thing", name: "Bad", icon: "<svg onload=x>", members: [] } }] }) } });
    const cpg = await host.homePage(cb, E, "Thing", [{ type: "cards", kind: "Thing", title: "Spaces", cover_icon: "icon", cover_badge: { field: "members", label: "Shared" } }]);
    const ci = cpg.page.kids.filter((k) => k.c === "section" && k.kids.length)[0].kids[0].p.items;
    ok("icons: cover_icon passes a plain icon name, cover_badge counts a list with its label", ci[0].cover_icon === "rocket" && ci[0].cover_badge === "Shared \u00b7 2", ci[0]);
    ok("icons: a value that is not a plain name is never passed; an empty list, no badge", !("cover_icon" in ci[1]) && !("cover_badge" in ci[1]), ci[1]);
    cat.fill = () => null;
    const none = await host.homePage(hb, E, "Thing", [{ type: "rows", kind: "Thing", title: "R" }]);
    ok("templates: no template to fill: the one quiet line, never a page drawn by hand", none.page && none.page.c === "shell_cant", none.page);
    cat.fill = real;
    const code = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8"), hp = code.slice(code.indexOf("function homePage("), code.indexOf("function listPage("));
    ok("templates: homePage writes no node of its own (no c: in it)", !/\bc: "/.test(hp), hp.match(/\bc: "[a-z_]+"/g));
  }

  console.log(failed ? failed + " failed" : "all passed");
  process.exit(failed ? 1 : 0);
})();
