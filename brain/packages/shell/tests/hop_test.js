// node brain/packages/shell/tests/hop_test.js · host.js project(): links(at, ...).id reads one more hop, the id of the record
// linked to each item (the Transcript About each call), in one GET /v1/nodes, as the person looking.
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const ACC = "33333333-3333-4333-8333-333333333333", A = "11111111-1111-4111-8111-111111111111", B = "22222222-2222-4222-8222-222222222222",
      TA = "55555555-5555-4555-8555-555555555555";
const asked = [];
const fetchFn = (u) => { asked.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
  if (u.startsWith("/v1/node/" + ACC)) return j({ id: ACC, body: { kind: "Account" }, facts: [], links: [
    { kind: 103, dir: "in", node: { id: A, body: JSON.stringify({ kind: "Meeting", title: "Sync" }) } },
    { kind: 103, dir: "in", node: { id: B, body: JSON.stringify({ kind: "Meeting", title: "Other" }) } } ] });
  if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [
    { id: A, links: [{ kind: 103, dir: "in", node: { id: TA, body: { kind: "Transcript", vexa_id: "7" } } },
                     { kind: 103, dir: "in", node: { id: ACC, body: { kind: "Note" } } }] },
    { id: B, links: [] } ] });
  return Promise.reject(new Error(u)) };
const recipe = { reads: [{ as: "p", read: { ids: "/param/key", ends: ["Meeting"], hops: ["Transcript"] } }],
  shape: { calls: { $each: { $ends: "/p", link: "about", code: 103, dir: "in", kind: "Meeting" },
    pick: { key: { $str: "@/id" }, title: { $str: "@/body/title" },
            transcript: { $first: { $ends: "@", link: "about", code: 103, dir: "in", kind: "Transcript" }, of: "/id" } } } } };
const brain = host.makeBrain(fetchFn, () => {});
brain.projections.calls = recipe;
brain.ask("projection", { name: "calls", params: { key: ACC } }).then((v) => {
  const rows = v && v[0] && v[0].calls;
  ok("each call carries the id of its Transcript", rows && rows[0].transcript === TA && rows[0].title === "Sync", rows);
  ok("a call with no Transcript carries none", rows && rows[1].transcript === undefined, rows);
  const hop = asked.filter((u) => u.startsWith("/v1/nodes?ids="));
  ok("one more read, of the linked records with their Transcript ends", hop.length === 1 && hop[0].includes(A) && hop[0].includes(B)
     && hop[0].includes("ends=1&ends_kinds=Transcript"), asked);
  return mineCheck().then(keptCheck);
}).then(() => { console.log(fails ? "hop FAILED " + fails : "hop all passed"); process.exit(fails ? 1 : 0) }, (e) => { console.log("FAIL", e); process.exit(1) });

// mine(): the viewer's own account collection (account-group:<me>, then the collection at its key), what is filed in it, one row
// each of the Type, with the Transcript About each
function mineCheck() {
  const ME = "88888888-8888-4888-8888-888888888888", G = "99999999-9999-4999-8999-999999999999", COLL = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        NOTE = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", seen = [];
  const f2 = (u) => { seen.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u === "/v1/whoami?space=0") return j({ caller: ME });
    if (u.startsWith("/v1/nodes?key=account-group%3A" + ME + "&of=" + ME)) return j({ nodes: [{ id: G }] });
    if (u.startsWith("/v1/nodes?key=meetings&of=" + G)) return j({ nodes: [{ id: COLL }] });
    if (u.startsWith("/v1/walk?node=" + COLL)) return j({ results: [{ id: A, depth: 1 }, { id: NOTE, depth: 1 }] });
    if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [
      { id: A, body: JSON.stringify({ kind: "Meeting", title: "Sync", status: "active" }), links: [{ kind: 103, dir: "in", node: { id: TA, body: { kind: "Transcript" } } }] },
      { id: NOTE, body: { kind: "Note" }, links: [] } ] });
    return Promise.reject(new Error(u)) };
  const b2 = host.makeBrain(f2, () => {});
  return b2.ask("mine", { account: "meetings", kind: "Meeting", each: { hops: ["Transcript"], pick: { title: { $str: "@/body/title" }, status: { $str: "@/body/status" },
    transcript: { $first: { $ends: "@", link: "about", code: 103, dir: "in", kind: "Transcript" }, of: "/id" } } } }).then((rows) => {
    ok("mine: the viewer's own Meetings, each with the id of its Transcript, other kinds left out",
       rows.length === 1 && rows[0].key === A && rows[0].title === "Sync" && rows[0].status === "active" && rows[0].transcript === TA, rows);
    ok("mine: the collection is found at its key in the viewer's own account group", seen.some((u) => u.startsWith("/v1/nodes?key=meetings&of=" + G)), seen);
    return b2.ask("mine", { account: "Bad name", kind: "Meeting", each: { pick: {} } }).then((r) => ok("mine: a bad collection name reads nothing", Array.isArray(r) && r.length === 0, r));
  });
}


// links(at, Filed, dir="out", kind="Collection"): where each record is filed. The core names it by id in filed_in; the collection is
// read as the person looking, so one they may not see gives no name
function keptCheck() {
  const SEEN = "cccccccc-cccc-4ccc-8ccc-cccccccccccc", HIDDEN = "dddddddd-dddd-4ddd-8ddd-dddddddddddd", reads = [];
  const f3 = (u) => { reads.push(u); const j = (b) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(b) });
    if (u.startsWith("/v1/node/" + ACC)) return j({ id: ACC, body: { kind: "Company" }, facts: [], links: [A, B].map((id) => (
      { kind: 103, dir: "in", node: { id, body: { kind: "Note", text: id === A ? "ours" : "shown" }, by: TA } })) });
    if (u.startsWith("/v1/nodes?ids=" + SEEN)) return j({ nodes: [{ id: SEEN, body: JSON.stringify({ kind: "Collection", name: "One team" }) }] });
    if (u.startsWith("/v1/nodes?ids=")) return j({ nodes: [{ id: A, links: [], filed_in: [{ dst: SEEN, by: TA }] }, { id: B, links: [], filed_in: [{ dst: HIDDEN, by: TA }] }] });
    return Promise.reject(new Error(u)) };
  const b3 = host.makeBrain(f3, () => {});
  b3.projections.kept = { reads: [{ as: "p", read: { ids: "/param/key", ends: ["Note"], hops: ["Collection"] } }],
    shape: { notes: { $each: { $ends: "/p", link: "about", code: 103, dir: "in", kind: "Note" }, pick: { text: { $str: "@/body/text" }, who: { $str: "@/by" },
      kept: { $each: { $ends: "@", link: "in", code: "in", dir: "out", kind: "Collection" }, pick: { key: { $str: "@/id" }, name: { $str: "@/body/name" } } } } } } };
  return b3.ask("projection", { name: "kept", params: { key: ACC } }).then((v) => {
    const rows = v && v[0] && v[0].notes;
    ok("a filed record names the collection it is kept in, and who wrote it", rows && rows[0].kept.length === 1 && rows[0].kept[0].name === "One team" && rows[0].who === TA, rows);
    ok("a collection the viewer may not read gives no name, nor its id", rows && rows[1].text === "shown" && JSON.stringify(rows[1]).indexOf(HIDDEN) < 0 && !(rows[1].kept || []).length, rows);
    ok("both collections are read together, once", reads.filter((u) => u.indexOf(SEEN) >= 0 && u.indexOf(HIDDEN) >= 0).length === 1, reads);
  });
}
