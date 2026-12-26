// node brain/packages/shell/tests/linked_test.js · view.linked: a column worked out from each row's links, never its
// stored field. Last met: the newest started_at of the completed Meetings the Person Attended (105, out), Meetings: how many. A row
// no read proves (no such link, a read cut short, a record not given) says Can't check.
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
const host = require("../ui/host.js");
let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const spec = host.linkedSpec({ linked: { last_met: { link: 105, dir: "out", kind: "Meeting", newest: "started_at", where: { status: ["completed"] }, count: "meetings" } } });
const CANT = "Can't check";
const mt = (id, at, status) => ({ id, body: JSON.stringify({ kind: "Meeting", started_at: at, status }) });
const link = (node, kind, dir) => ({ kind: kind || 105, dir: dir || "out", node });
const P = (id, links, more) => Object.assign({ id, links }, more || {});
const ans = { nodes: [
  P("a", [link(mt("m1", "2026-12-01T10:00:00Z", "completed")), link(mt("m2", "2026-12-20T10:00:00Z", "scheduled")), link(mt("m0", "2026-11-01T10:00:00Z", "completed"))]),
  P("b", []),
  P("c", [link(mt("m3", "2026-12-02T10:00:00Z", "completed"))], { links_next: "x" }),
  P("d", [link(mt("m4", "2026-12-03T10:00:00Z", "completed")), Object.assign(link(null), { node_too_large: true })]),
  P("e", [link(mt("m5", "2026-12-04T10:00:00Z", "completed"), 103), link(mt("m6", "2026-12-05T10:00:00Z", "completed"), 105, "in")]),
], unread: [{ id: "f" }] };
const v = host.linkedValues(spec, ans, ["a", "b", "c", "d", "e", "f", "g"], CANT);
ok("the spec is read: one column, Last met, counting into meetings", !!spec && Object.keys(spec).join() === "last_met");
ok("two Attended Meetings, one completed and one scheduled later: the completed one's time", v.a.last_met === "2026-12-01T10:00:00Z", v.a);
ok("and how many completed it Attended", v.a.meetings === 2, v.a);
ok("none linked: Can't check, never the stored field", v.b.last_met === CANT && v.b.meetings === CANT, v.b);
ok("a read cut short (links_next): Can't check", v.c.last_met === CANT && v.c.meetings === CANT, v.c);
ok("a linked record not given (too large): Can't check", v.d.last_met === CANT, v.d);
ok("links of another kind, or the other way: not counted", v.e.last_met === CANT, v.e);
ok("a row the core could not read (unread): Can't check", v.f.last_met === CANT, v.f);
ok("a row not in the answer at all: Can't check", v.g.last_met === CANT, v.g);
ok("a spec without a link code or direction is no spec", host.linkedSpec({ linked: { last_met: { link: "Attended", dir: "out", kind: "Meeting", newest: "started_at" } } }) === null);

// names: each linked record of the kinds named, its name and a link; none linked: blank; a read cut short: Can't check
const ws = host.linkedSpec({ linked: { asks: { link: 103, dir: "out", kind: ["Company", "Person"], names: "name" } } });
const rec = (id, kind, name) => ({ id, body: JSON.stringify({ kind, name }) });
const wv = host.linkedValues(ws, { nodes: [
  P("t1", [link(rec("c1", "Company", "Example Health"), 103), link(rec("p1", "Person", "Ruth"), 103), link(rec("x1", "Conversation", "thread"), 103), link(rec("c2", "Company", "Other Ltd"), 103, "in")]),
  P("t2", []),
  P("t3", [link(rec("c3", "Company", "Third Ltd"), 103)], { links_next: "x" }),
] }, ["t1", "t2", "t3"], CANT);
ok("names: a spec whose kind is a list, with names in place of newest", !!ws && Object.keys(ws).join() === "asks", ws);
ok("its Companies and Persons About it, out, each a key, name and kind; another kind or the other way not", JSON.stringify(wv.t1.asks) === JSON.stringify([
  { key: "c1", name: "Example Health", kind: "Company" }, { key: "p1", name: "Ruth", kind: "Person" }]), wv.t1);
ok("none linked: an empty list (blank), not Can't check", Array.isArray(wv.t2.asks) && wv.t2.asks.length === 0, wv.t2);
ok("a read cut short: Can't check", wv.t3.asks === CANT, wv.t3);
ok("names with newest is no spec", host.linkedSpec({ linked: { asks: { link: 103, dir: "out", kind: "Company", names: "name", newest: "at" } } }) === null);
// a newest over several kinds (Last talked: calls and emails) is a spec when each kind has its time field
ok("a list of kinds with a time field each is a spec", host.linkedSpec({ linked: { asks: { link: 103, dir: "out", kind: ["Company"], newest: "at" } } }) !== null);
// a column over the core's Filed link (link "in"): what is filed in a space; /nodes names that link's kind as
// the text "in", and a number kind given as text still matches its number
const fspec = host.linkedSpec({ linked: { people: { link: "in", dir: "in", kind: "Person", names: "name" }, last_call: { link: "in", dir: "in", kind: "Meeting", newest: "started_at", where: { status: ["completed"] } } } });
ok("a Filed (link \"in\") column is a spec", fspec && fspec.people && fspec.last_call, fspec);
const pe = (id, name) => ({ id, body: JSON.stringify({ kind: "Person", name }) });
const fv = host.linkedValues(fspec, { nodes: [P("s", [link(pe("p1", "Ben Example"), "in", "in"), link(mt("m9", "2026-12-10T10:00:00Z", "completed"), "in", "in"), link(pe("p2", "Not filed"), 103, "in")])] }, ["s"], CANT);
ok("Filed: the people filed in the space, by name", Array.isArray(fv.s.people) && fv.s.people.length === 1 && fv.s.people[0].name === "Ben Example", fv.s.people);
ok("Filed: its newest completed call", fv.s.last_call === "2026-12-10T10:00:00Z", fv.s.last_call);
// "Filed": the same Filed link by its name, read with link_kind=in, matched as "in"
const nspec = host.linkedSpec({ linked: { people: { link: "Filed", dir: "in", kind: "Person", names: "name" } } });
ok("a Filed (link \"Filed\") column is a spec", nspec && nspec.people, nspec);
const nv = host.linkedValues(nspec, { nodes: [P("s", [link(pe("p1", "Ben Example"), "in", "in"), link(pe("p3", "Ruth Ames"), "in", "out"), link(pe("p2", "Linked otherwise"), 105, "in")])] }, ["s"], CANT);
ok("Filed by name: the people filed in the space, only those", Array.isArray(nv.s.people) && nv.s.people.length === 1 && nv.s.people[0].name === "Ben Example", nv.s.people);
const H = require("fs").readFileSync(require("path").join(__dirname, "../ui/host.js"), "utf8");
ok("Filed is read with link_kind=in beside the other links", /q \+ "&link_kind=in"/.test(H) && /filedIn\(spec\)/.test(H));
const tv = host.linkedValues(spec, { nodes: [P("t", [link(mt("m7", "2026-12-06T10:00:00Z", "completed"), "105")])] }, ["t"], CANT);
ok("a number kind given as text matches", tv.t.last_met === "2026-12-06T10:00:00Z", tv.t);
// fields: the row's one linked record of a kind, one hop, its own fields as the row's columns <key>_<field>
const cspec = host.linkedSpec({ linked: { company: { link: 103, dir: "out", kind: "Company", fields: ["domain", "team_size", "open_count", "used_at"] } } });
const co = (id, b) => ({ id, body: JSON.stringify(Object.assign({ kind: "Company" }, b)) });
ok("fields: a spec, its columns company_<field>, all four drawn", !!cspec && JSON.stringify(host.linkedCols(cspec)) === JSON.stringify({ all: ["company_domain", "company_team_size", "company_open_count", "company_used_at"], drawn: ["company_domain", "company_team_size", "company_open_count", "company_used_at"] }), host.linkedCols(cspec));
const cv = host.linkedValues(cspec, { nodes: [
  P("g1", [link(co("c1", { domain: "larkfield.test", team_size: "51-200", open_count: 12, used_at: ["Zoom", "Meet"], secret: "x" }), 103), link(rec("p1", "Person", "Ruth"), 103)]),
  P("g2", []),
  P("g3", [link(co("c2", { domain: "a.test" }), 103), link(co("c3", { domain: "b.test" }), 103)]),
  P("g4", [link(co("c4", { domain: "cut.test" }), 103)], { links_next: "x" }),
  P("g5", [link(co("c5", { domain: "x.test" }), 103), Object.assign(link(null, 103), { node_too_large: true })]),
  P("g6", [link(co("c6", { domain: "in.test" }), 103, "in")]),
  P("g7", [link(co("c7", { domain: "same.test" }), 103), link(co("c7", { domain: "same.test" }), 103)]),
] }, ["g1", "g2", "g3", "g4", "g5", "g6", "g7", "g8"], CANT);
ok("fields: the linked Company's words, number and list; another kind and a field not named not drawn", cv.g1.company_domain === "larkfield.test" && cv.g1.company_team_size === "51-200" && cv.g1.company_open_count === 12 && cv.g1.company_used_at === "Zoom, Meet" && cv.g1.secret === undefined && cv.g1.company === undefined, cv.g1);
ok("fields: none linked: blank, never the stored field", cv.g2.company_domain === "" && cv.g2.company_team_size === "", cv.g2);
ok("fields: two Companies linked: which one is not known, Can't check", cv.g3.company_domain === CANT, cv.g3);
ok("fields: a read cut short, a record not given, the row unread: Can't check", cv.g4.company_domain === CANT && cv.g5.company_domain === CANT && cv.g8.company_domain === CANT, [cv.g4, cv.g5, cv.g8]);
ok("fields: a link the other way does not count", cv.g6.company_domain === "", cv.g6);
ok("fields: one Company linked twice is one", cv.g7.company_domain === "same.test", cv.g7);
const no = (d) => host.linkedSpec({ linked: { company: Object.assign({ link: 103, dir: "out", kind: "Company", fields: ["domain"] }, d) } }) === null;
ok("fields: not with names, newest, count, opens, shows, says or where; a list of kinds; no field; nine; a repeat; a column past 40", no({ names: "name" }) && no({ newest: "at" }) && no({ count: "n" }) && no({ opens: "o" }) && no({ shows: "s" }) && no({ says: { never: "x" } }) && no({ where: { a: ["b"] } }) && no({ kind: ["Company"] }) && no({ fields: [] }) && no({ fields: ["a", "b", "c", "d", "e", "f", "g", "h", "i"] }) && no({ fields: ["domain", "domain"] }) && no({ fields: ["x".repeat(40)] }) && no({ fields: ["Domain"] }));
ok("fields: beside a newest column, each keeps its own", JSON.stringify(host.linkedCols(host.linkedSpec({ linked: { last_met: { link: 105, dir: "out", kind: "Meeting", newest: "started_at", count: "meetings" }, company: { link: 103, dir: "out", kind: "Company", fields: ["domain"] } } }))) === JSON.stringify({ all: ["last_met", "meetings", "company_domain"], drawn: ["company_domain"] }));
// a saved list's own linked columns (SavedList.linked): a list of Notes shows each note's Company
const sl = host.savedOf({ id: "s1", body: JSON.stringify({ kind: "SavedList", row_type: "Note", name: "Pool", columns: ["title", "company_domain"], linked: { company: { link: 103, dir: "out", kind: "Company", fields: ["domain"] } } }) }, "Note");
ok("a saved list carries its linked, read as an Entry's", !!sl && !!host.linkedSpec({ linked: sl.linked }) && host.linkedCols(host.linkedSpec({ linked: sl.linked })).drawn.join() === "company_domain" && sl.columns.join() === "title,company_domain", sl);
ok("a saved list without linked carries none", host.savedOf({ id: "s2", body: JSON.stringify({ kind: "SavedList", row_type: "Note", name: "P" }) }, "Note").linked === null);
// an entry the Shell leaves out is named, never gone without a word: its columns and why
const raw = { company: { link: "About", dir: "out", kind: "Company", fields: ["domain", "team_size"] },
  firm: { link: 103, dir: "out", kind: "Company", fields: ["a_very_long_field_name_of_thirty_three"] },
  odd: { link: 103, dir: "out", kind: "Company" }, fine: { link: 103, dir: "out", kind: "Company", fields: ["domain"] },
  via: { via: [{ link: "WorksAt", dir: "out" }], kind: "Company", names: "name" }, filed: { link: "Filed", dir: "in", kind: "Person", fields: ["name"] } };
const kept = host.linkedSpec({ linked: raw });
const dr = host.linkedDropped(raw, kept);
ok("dropped: a link by its name, its columns", dr.company_domain === "linked_by_name" && dr.company_team_size === "linked_by_name" && dr.company === "linked_by_name", dr);
ok("dropped: a column past 40", dr.firm_a_very_long_field_name_of_thirty_three === "linked_too_long", dr);
ok("dropped: any other shape", dr.odd === "linked_not_read", dr);
ok("dropped: a via by its name", dr.via === "linked_by_name", dr);
ok("kept ones are not named: fine, and Filed by its name", dr.fine_domain === undefined && dr.filed_name === undefined && kept.fine && kept.filed, dr);
ok("dropped: nothing for none", JSON.stringify(host.linkedDropped(null, null)) === "{}");
// a list's columns: a linked one is no field of its Type and still a column (a Type whose fields moved to links keeps them)
const T = { fields: { name: {}, domain: {} }, relations: { country: { kind: "Country", dir: "out", code: 176 } }, retired_fields: ["industry", "last_met"], list_columns: ["name", "industry", "last_met", "meetings", "bad", "ghost"],
  list_view: { linked: { industry: { link: 177, dir: "out", kind: "Industry", names: "name" }, bad: { link: "InSector", dir: "out", kind: "Sector", names: "name" },
    last_met: { link: 103, dir: "out", kind: "Meeting", newest: "started_at", count: "meetings" } } } };
ok("columns: a field, each linked column and its count, one the Shell cannot read; a name nothing declares is none", host.listColumns(T).join() === "name,industry,last_met,meetings,bad", host.listColumns(T));
ok("columns: none for a Type that lists none", host.listColumns({ fields: { name: {} } }).length === 0);
// a field that moved to links: what the record still holds, until a link is there
ok("moved: nothing linked yet: the value the record holds", host.movedValue(T, { industry: "IT services" }, "industry", []) === "IT services");
ok("moved: a field whose name its relation took: the same", host.movedValue(T, { country: "IN" }, "country", []) === "IN" && host.movedValue(T, {}, "country", []).length === 0);
ok("moved: a link there: the link, never the old value", host.movedValue(T, { industry: "IT services" }, "industry", [{ key: "i1", name: "Software" }])[0].name === "Software");
ok("moved: Can't check stays, a time is only what the links prove, a name not retired is never read", host.movedValue(T, { industry: "x" }, "industry", CANT) === CANT
  && host.movedValue(T, { last_met: "2026-01-01" }, "last_met", "Never met") === "Never met" && host.movedValue(T, { sector: "x" }, "sector", []).length === 0);
const W = require("./compiled.js").WORDS.sentences || {};
ok("each why has its sentence", ["linked_by_name", "linked_too_long", "linked_not_read"].every(function (k) { return typeof W[k] === "string" && W[k].length > 0 }), W);
// ── a move that is over (transferred): no link, nothing, however the record once read ──
const over = Object.assign({}, T, { list_view: { linked: { industry: { link: 177, dir: "out", kind: "Industry", names: "name", transferred: true } } } });
ok("moved: once the package says transferred, the old value is never shown", J0(host.movedValue(over, { industry: "IT services" }, "industry", [])) === "[]");
function J0(x) { return JSON.stringify(x) }
// ── view.facts: a row's mark and columns from its own facts ──
const factView = { facts: { face: { kind: "logo", off: "logo_removed", value: "url", shape: "square" }, columns: [{ key: "headcount", label: "Headcount", kind: "headcount", value: "count", as: "number" }] } };
const factSpec = host.factsSpec(factView), F = (kind, more) => ({ body: Object.assign({ kind }, more || {}) }), U1 = "/v1/bytes/11111111-1111-4111-8111-111111111111";
ok("facts: its kinds, each once", J0(factSpec.kinds) === '["logo","logo_removed","headcount"]', factSpec && factSpec.kinds);
ok("facts: a declaration that does not fit gives none", host.factsSpec({}) === null && host.factsSpec({ facts: { face: { kind: "Logo", value: "url" }, columns: [{ key: "-x", label: "X", kind: "a", value: "b" }] } }) === null);
let factGot = host.factRow(factSpec, [F("logo", { url: U1 }), F("headcount", { count: 41 }), F("headcount", { count: 12 })], CANT);
ok("facts: the newest of each", factGot.shell_av === "square" && factGot.shell_img === U1 && factGot.headcount === 41, factGot);
factGot = host.factRow(factSpec, [F("logo_removed"), F("logo", { url: U1 })], CANT);
ok("facts: taken away since: initials; no count: blank", factGot.shell_av === "square" && !("shell_img" in factGot) && factGot.headcount === "", factGot);
factGot = host.factRow(factSpec, [F("logo", { url: "javascript:alert(1)" })], CANT); ok("facts: an address no picture may have is never drawn", !("shell_img" in factGot), factGot);
ok("facts: not read yet; a read that failed", host.factRow(factSpec, undefined, CANT).headcount === "\u2026" && host.factRow(factSpec, null, CANT).headcount === CANT);
// ── a board that names linked columns ──
const bv = { name: "title", owner: "owner", sub: "owner_name", src: "meeting", over: "company" };
const bs = { owner: { link: 150, dir: "out", kind: "Person", names: "name" }, meeting: { link: 103, dir: "out", kind: "Meeting", names: "title" }, company: { link: 103, dir: "out", kind: "Company", names: "name" } };
const card = { id: "k1", body: JSON.stringify({ kind: "X", title: "Send it", owner_name: "Ruth", stage: "todo" }) };
let bb = host.boardLinked([card], bv, bs, { k1: { owner: [{ key: "p1", name: "Ana Example" }], meeting: [{ key: "m1", name: "Kickoff" }], company: [{ key: "c1", name: "Larkfield" }, { key: "c2", name: "Beta" }] } }, {})[0].body;
ok("board: owner and src by id, a name in words, its own fields as they are", bb.owner === "p1" && bb.meeting === "m1" && bb.company === "Larkfield, Beta" && bb.owner_name === "Ruth" && bb.title === "Send it", bb);
bb = host.boardLinked([{ id: "k1", body: { owner: "old" } }], bv, bs, { k1: { owner: CANT, meeting: [], company: [] } }, {})[0].body;
ok("board: a read that proves nothing changes nothing", bb.owner === "old" && !("meeting" in bb), bb);
bb = host.boardLinked([{ id: "k1", body: { name: "D" } }], { name: "name", src: "meeting_call" }, { meeting: { link: 103, dir: "out", kind: "Meeting", newest: "started_at", opens: "meeting_call" } }, { k1: { meeting: "2026-12-01T10:00:00Z", meeting_call: "m9" } }, {})[0].body;
ok("board: the newest call's id under its opens name", bb.meeting_call === "m9", bb);
// a finished move (transferred) and a read that proves nothing: hidden, cut short, failed. The old value goes everywhere, the card says so
const ts = host.linkedSpec({ linked: { owner: { link: 150, dir: "out", kind: "Person", names: "name", transferred: true } } }), before = host.linkedSpec({ linked: { owner: { link: 150, dir: "out", kind: "Person", names: "name" } } });
const heldOld = { id: "k1", body: JSON.stringify({ kind: "X", title: "Send it", owner: "p-old", owner_name: "Old Owner", stage: "todo" }) }, tb = { name: "title", owner: "owner", sub: "owner_name" };
const flow1 = { field: "stage", stages: { todo: { kind: "open" } } };
[["hidden", { nodes: [{ id: "k1", links: [{ kind: 150, dir: "out", node: null }] }] }], ["cut short", { nodes: [{ id: "k1", links: [], links_next: "x" }] }], ["failed", null], ["no answer at all", undefined]].forEach(([what, answer]) => {
  const got = answer === undefined ? null : host.linkedValues(ts, answer, ["k1"], CANT), r = host.boardLinked([heldOld], tb, ts, got, {})[0];
  ok("board, moved, " + what + ": the old owner is gone and named not known", !("owner" in r.body) && r.body.shell_cant.join() === "owner", r.body);
  const pg = host.boardPage("B", flow1, [r], tb, "X", {}, {}, null, "X", null, null, {}, { "p-old": "Old Owner" }), s = J0(pg), narrowed = J0(host.boardPage("B", flow1, [r], tb, "X", {}, {}, "p-old", "X", null, null, {}, { "p-old": "Old Owner" }));
  ok("board, moved, " + what + ": no tab or name from the old owner; the card says it", !/Old Owner|p-old/.test(s) && !/Old Owner/.test(narrowed) && s.indexOf('"foot":') > 0, s);
  const w = host.boardLinked([heldOld], tb, before, answer === undefined ? null : host.linkedValues(before, answer, ["k1"], CANT), {})[0];
  ok("board, move not over, " + what + ": what the record holds stays", w.body.owner === "p-old" && !w.body.shell_cant.length, w.body);
});
ok("facts: a column may not take the row's own names", ["key", "shell_av", "shell_x"].every((k) => host.factsSpec({ facts: { columns: [{ key: k, label: "X", kind: "a", value: "b" }] } }) === null));
(async () => {
  const asked = [], b = host.makeBrain((u) => { asked.push(u); const id = "11111111-1111-4111-8111-111111111111";
    return Promise.resolve(/fact_kinds/.test(u) ? { status: 200, ok: true, json: () => Promise.resolve({ nodes: [{ id, body: "{}", facts: [{ id: "f1", at: "2026-12-01T00:00:00Z", body: JSON.stringify({ kind: "headcount", count: 3 }) }, { id: "f2", at: "2026-12-02T00:00:00Z", body: JSON.stringify({ kind: "headcount", count: 5 }) }], links: [] }] }) } : { status: 500, ok: false, json: () => Promise.resolve({}) }) }, () => {});
  const m = await b.factRows(factSpec, [{ id: "11111111-1111-4111-8111-111111111111" }]);
  // faces of many records at once: one read of facts per 50, never one a record
  const all = []; for (let i = 0; i < 60; i++) all.push("11111111-1111-4111-8111-" + String(100000000000 + i)); const fetched = [];
  const TY = { kind: "Type", for: "Org", list_view: { facts: { face: { kind: "logo", off: "logo_removed", value: "url", shape: "square" } } } };
  const fb = host.makeBrain((u) => { fetched.push(u); const q = new URLSearchParams(u.split("?")[1] || ""), js = (nodes) => Promise.resolve({ status: 200, ok: true, json: () => Promise.resolve({ nodes, operator: "op", id: "t1", by: "op", vouched: true, body: JSON.stringify(TY) }) });
    if (q.get("ids")) return js(q.get("ids").split(",").map((id) => ({ id, body: JSON.stringify({ kind: "Org", name: id }), links: [], facts: q.get("fact_kinds") ? [{ id: "f" + id, at: "2026-12-01T00:00:00Z", body: JSON.stringify({ kind: "logo", url: "/v1/bytes/" + id }) }] : [] })));
    if (q.get("key")) return js([{ id: "t1", key: q.get("key"), by: "op", vouched: true, body: JSON.stringify(TY), facts: [], links: [] }]);
    return js([]) }, () => {});
  const fs1 = await Promise.all(all.map((id) => fb.faceOf(id))), reads = fetched.filter((u) => /fact_kinds=logo/.test(u));
  ok("faces: 60 records, 2 reads of facts, each its own mark", reads.length === 2 && fs1.every((x, i) => x && x.square && x.url === "/v1/bytes/" + all[i]), [reads.length, fetched.map((u) => u.slice(0, 160)), fs1[0]]);
  ok("facts: read for the rows, newest first", host.factRow(factSpec, m["11111111-1111-4111-8111-111111111111"], CANT).headcount === 5 && asked.length === 1 && /fact_kinds=logo,logo_removed,headcount/.test(asked[0]), [m, asked]);
})().then(() => {
console.log(failed ? failed + " failed" : "linked all passed");
process.exit(failed ? 1 : 0);
});
