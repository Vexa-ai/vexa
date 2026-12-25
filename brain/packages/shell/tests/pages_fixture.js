/* A made-up page for a look and for tests: an Objective, its Concerns, Boxes, Statements and Suggestions, and made-up sowings,
   behind a brain that answers as host.js does (about, find, factsOf, flow, byId, write). No real person, place or figure.
   pagesFixture({now}) -> {brain, root, records, writes, ids}: the records may be changed and the page read again. */
(function (root, factory) { if (typeof module === "object" && module.exports) module.exports = factory(); else root.pagesFixture = factory() })(typeof self !== "undefined" ? self : this, function () {
  return function (opt) {
    var OP = "0a0a0a0a-0000-4000-8000-00000000000a", now = (opt && opt.now) || Date.now(), seed = 7, n = 0, recs = {}, links = [], facts = [], writes = [];
    function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647 }
    function add(body) { var id = "00000000-0000-4000-8000-" + ("000000000000" + (++n).toString(16)).slice(-12); recs[id] = { id: id, rev: 1, by: OP, at: new Date(now - 36e5).toISOString(), body: body }; return id }
    function about(a, b) { links.push([a, b]); return a }
    function ago(h) { return new Date(now - h * 36e5).toISOString() }
    var beds = [["Mint Bed", .9], ["Rose Walk", .8], ["Bean Row", .7], ["Pea Row", .6], ["Leek Bed", .5], ["Herb Corner", .4], ["Onion Patch", .3], ["Thyme Strip", .2]]
      .map(function (a) { return { name: a[0], p: a[1], id: add({ kind: "Bed", name: a[0] }) } });
    var plat = [["seed_tray", .5], ["pot", .8], ["open_ground", 1]];
    for (var i = 0; i < 600; i++) {
      var h = i < 24 ? .1 + i * .05 : 2 + rnd() * 600, a = beds[Math.floor(Math.pow(rnd(), 2) * beds.length)], x = rnd(), y = rnd();
      var day = new Date(now - h * 36e5).getUTCHours(); if (i >= 24 && (day >= 21 && rnd() < .5)) continue;
      var pf = plat.filter(function (q) { return x <= q[1] })[0][0], o = i < 24 ? (i * 5 % 24 < 12 ? "in" : i * 5 % 24 < 18 ? "slugs" : "rotted") : y < a.p ? "in" : y < a.p + (1 - a.p) * .5 ? "slugs" : y < a.p + (1 - a.p) * .8 ? "rotted" : "frost";
      add({ kind: "Sowing", name: a.name, bed: a.name, bed_id: a.id, sown_in: pf, outcome: o, at: ago(h), tries: rnd() < .5 ? 1 : rnd() < .5 ? 2 : 3 });
    }
    var OUT = [{ value: "in", label: "Came up", tone: "good" }, { value: "slugs", label: "Eaten by slugs", tone: "wait" }, { value: "frost", label: "Lost to frost", tone: "off" }, { value: "rotted", label: "Rotted", tone: "bad" }];
    var ASK = { kind: "Sowing", time: "at" }, ask = function (h, more) { return Object.assign({}, ASK, { hours: h }, more || {}) };
    var root = add({ kind: "Objective", name: "Harvest", goal: "Every seed comes up, quickly, and brings a crop." }), order = 0, ids = {};
    function concern(q) { return about(add({ kind: "Concern", question: q, order: ++order }), root) }
    function box(c, key, b, seen) { var id = (ids[key] = about(add(Object.assign({ kind: "Box", stage: "live", order: ++order }, b)), c)); recs[id].at = ago(seen || 3); return id }   // at: the brain's time of its last write
    function says(b, key, s) { return (ids["s:" + key] = about(add(Object.assign({ kind: "Statement", key: key, order: ++order }, s)), b)) }
    var c1 = concern("What came up this week?");
    box(c1, "now", { name: "Right now", shows: "table", ask: ask(2), columns: [{ label: "Bed", field: "bed" }, { label: "Where", field: "sown_in" }, { label: "What happened", field: "outcome" }, { label: "When", field: "at" }], values: OUT.concat([{ value: "seed_tray", label: "Seed tray" }]), split: "outcome" });
    box(c1, "getin", { name: "Which trays do best?", why: "Eaten by slugs means the copper ring was off. Rotted means the soil stayed wet.", shows: "graph", graph: "stacked", ask: ask(168), by: "sown_in", split: "outcome", values: OUT.concat([{ value: "seed_tray", label: "Seed tray" }]), share: { outcome: "in" },
      presets: [{ label: "Last 7 days", hours: 168 }, { label: "Last 30 days", hours: 720 }] });
    var c2 = concern("What eats the seedlings?");
    var w = box(c2, "why", { name: "What happened to the seedlings?", shows: "explanation" });
    says(w, "more", { text: "Slugs took more than usual: {slugs} of the last {all}.", question: ask(2), counts: { slugs: { outcome: "slugs" } }, fresh: 1, check: { left: "slugs", op: "gt", right: "all", times: 0.2 } });
    says(w, "ours", { text: "Few of them rotted: {rotted}.", question: ask(2), counts: { rotted: { outcome: "rotted" } }, fresh: 1, check: { left: "rotted", op: "lt", right: "all", times: 0.5 } });
    says(w, "quiet", { text: "No frost this week.", question: ask(168), counts: { frost: { outcome: "frost" } }, check: { left: "frost", op: "eq", right: 0 } });
    says(w, "so", { text: "So ring the beds before dusk.", rests: ["more", "ours"] });
    facts.push({ id: ids["s:quiet"], at: ago(.4), body: { kind: "checked", state: "false", counts: { frost: 2, all: 100 }, at: ago(.4) } });
    facts.push({ id: ids["s:more"], at: ago(3), body: { kind: "rewritten", text: "Slugs took more than usual: {slugs} of the last {all}.", prev: "Slugs took as many as usual.", why: "It stopped being true" } });
    facts.push({ id: ids["s:more"], at: ago(3.2), body: { kind: "checked", state: "cant", at: ago(3.2) } });
    var tr = box(c2, "tries", { name: "Does sowing again pay?", why: "A bare patch is sown again.", shows: "graph", graph: "bars", ask: ask(720), by: "tries", share: { outcome: "in" }, values: [{ value: "1", label: "1 try", tone: "good" }, { value: "2", label: "2 tries", tone: "good" }, { value: "3", label: "3 tries", tone: "good" }] });
    says(tr, "worth", { text: "A second sowing still comes up {in} times.", question: ask(720, { where: { path: "record.tries", op: "eq", value: 2 } }), counts: { "in": { outcome: "in" } }, check: { left: "in", op: "gt", right: 5 } });
    var c3 = concern("Is the new compost worth it?");
    box(c3, "hours", { name: "Sowings an hour", shows: "graph", graph: "stacked", every: "hour", ask: ask(24), split: "outcome", values: OUT, presets: [{ label: "Today", hours: 24 }, { label: "Two days", hours: 48 }, { label: "A week", hours: 168 }] });
    box(c3, "idea1", { name: "Before and after the compost", why: "Fewer seeds rotted after it.", shows: "graph", stage: "proposed" });
    box(c3, "build", { name: "Seeds by bed", shows: "table", stage: "building" });
    var c4 = concern("Which beds lag behind?");
    box(c4, "who", { name: "Beds that lag", why: "Each square is one sowing, oldest first. The worst come first.", shows: "table", ask: ask(48), by: "bed", link: "bed_id", split: "outcome", values: OUT, least: 3, sort: "least", share: { outcome: "in" }, columns: [{ label: "Their sowings", squares: "yes" }, { label: "Came up", count: { outcome: "in" } }] });
    var lt = box(c4, "less", { name: "Which beds stay bare", why: "Each dot is a bed. Higher up, more of its seeds came up.", shows: "graph", graph: "dots", ask: ask(720), by: "bed", link: "bed_id", share: { outcome: "in" }, least: 5 }, 24 * 20);
    says(lt, "two", { text: "One bed has more than {all} sowings.", question: { kind: "Nobody", time: "at" }, counts: {}, check: { left: "all", op: "gt", right: 1 } });
    box(c4, "idea2", { name: "Which beds do we help first?", why: "You asked who waits longest.", shows: "table", stage: "proposed" });
    var c5 = concern("Is there enough to pick?");
    box(c5, "text", { name: "Why beds gave no crop", shows: "graph", graph: "bars", ask: { kind: "Nobody", time: "at", hours: 24 }, by: "why" });
    var c6 = concern("Can we sow more next spring?");
    box(c6, "idea3", { name: "How many beds can we water at once?", why: "You were looking at how busy it is.", shows: "graph", stage: "proposed" });
    function next(key, on, s) { var id = (ids[key] = about(add(Object.assign({ kind: "Suggestion", stage: "proposed", order: ++order }, s)), root)); on.forEach(function (k) { about(id, ids["s:" + k]) }); return id }
    next("n1", ["more"], { title: "Ring the beds with copper", sort: "Half-bed trial", tool: "start_test", inputs: { change: "A copper ring round the bed after sowing", share: "Half of new beds", stops: "When 50 seeds have come up each way, or if this way does worse" }, why: "Slugs do not cross copper." });
    next("n2", ["worth"], { title: "Wait between sowings", sort: "Half-bed trial", tool: "start_test", inputs: { change: "Wait three days before another sowing", share: "Half of new beds" } });
    next("n3", ["two"], { title: "Find out why some beds stay bare", sort: "New agent session", tool: "start_session", inputs: { brief: "Look at the beds whose seeds come up least, and say what they share.", about: beds[2].id }, stage: "running" });
    next("n5", ["ours"], { title: "Read the rotted ones", sort: "New agent session", tool: "", inputs: { brief: "Read the sowings that rotted today and say what they share." } });
    next("n4", ["quiet"], { title: "Never shown: its reason fell", tool: "x", inputs: {} });

    // ── the brain ──
    function holds(c, b) {
      if (!c) return true; if (c.all) return c.all.every(function (k) { return holds(k, b) }); if (c.any) return c.any.some(function (k) { return holds(k, b) });
      var v = b[c.path.replace("record.", "")], t = Date.parse(v);
      return c.op === "eq" ? v === c.value : c.op === "missing" ? v === undefined : c.op === "past_within" ? t <= now && t >= now - c.value * 1000 : false;
    }
    var flow = { field: "stage", moves: { build: { from: ["proposed"], to: "building" }, drop: { from: ["proposed"], to: "removed" }, run: { from: ["proposed"], to: "running" }, withdraw: { from: ["proposed"], to: "withdrawn" } }, stages: {} };
    var copy = function (v) { return JSON.parse(JSON.stringify(v)) };
    var group = {};
    var brain = {
      now: function () { return now },
      operator: function () { return OP },   // the installer writes every record here as the operator
      who: async function (p) { return { is_operator: p === OP, in_operator_group: group[p] === true, email_verified_matches: null } },   // the core's GET /v1/who
      href: function (id) { return recs[id] ? "#" + id : null },
      byId: async function (id) { return recs[id] ? copy(recs[id]) : null },
      ask: async function (call, args) { var r = recs[args.key || (args.params && args.params.key)]; return call === "read" && r ? { name: r.body.name, fields: copy(r.body) } : null },
      about: async function (ids2, kinds) { var o = {}; ids2.forEach(function (id) { if (recs[id]) o[id] = Object.assign(copy(recs[id]), { ends: links.filter(function (l) { return l[0] === id || l[1] === id }).map(function (l) { var d = l[1] === id ? "in" : "out"; return Object.assign(copy(recs[d === "in" ? l[0] : l[1]]), { dir: d }) }).filter(function (e) { return kinds.indexOf(e.body.kind) >= 0 }) }) }); return o },
      find: async function (a) { if (a.kind === "Nobody") return null; if (a.where && !a.where.all && !a.where.any) throw new Error("400 where is {all: [...]} or {any: [...]}"); var all = Object.keys(recs).map(function (k) { return recs[k] }).filter(function (r) { return r.body.kind === a.kind && holds(a.where, r.body) }).reverse(), f = Number(a.cursor || 0); return { results: copy(all.slice(f, f + 50)), cursor: f + 50 < all.length ? String(f + 50) : null } },
      factsOf: async function (ids2, kinds) { return copy(facts.filter(function (f) { return ids2.indexOf(f.id) >= 0 && kinds.indexOf(f.body.kind) >= 0 })) },
      flow: async function () { return flow },
      write: async function (ops) { writes.push(copy(ops)); if (brain.refuse) throw new Error("409"); ops.forEach(function (o) { if (o.op === "edit") { if (recs[o.id].rev !== o.rev) throw new Error("409"); o.patch.forEach(function (p) { recs[o.id].body[p.path[0]] = "set" in p ? p.set : p["new"] }); recs[o.id].at = new Date(now).toISOString(); recs[o.id].rev++ } }); return { results: [] } },
    };
    return { OP: OP, group: group, brain: brain, root: root, records: recs, facts: facts, writes: writes, ids: ids, add: add, link: about, now: now, ago: ago };
  };
});
