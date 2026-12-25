/* node brain/packages/shell/tests/ui_test.js · the sidebar, the Board, the Tally and the substrate filter, against a brain
   made of plain records */
const { readSidebar, sidebar, drawSidebar, startOps, pinOps, unpinOps, showOps, moveOps, switchOps, themeOps, themeOf, PINS_KEY, PIN_FACTS, IN, applyOrder, orderOf } = require("../ui/sidebar.js");
const { ownedKinds, isDrawable } = require("../ui/drawable.js");
const { readFlow, drawableItems, boardModel, drawBoard } = require("../ui/board.js");
const { tallyModel, drawTally } = require("../ui/tally.js");
const { LABELS, MISSING } = require("./compiled.js");

let failed = 0;
function check(name, ok, why) { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : " " + JSON.stringify(why))); if (!ok) failed++; }
async function refused(run) { try { await run(); return false } catch (e) { return true } }

const OP = "op";
function brainOf(records, filed, more) {
  return Object.assign({
    operator: async function () { return OP },
    byKey: async function (key) { return records[key] || null },
    byId: async function (id) { return Object.values(records).find(function (r) { return r.id === id }) || null },
    members: async function (id) { return filed[id] || [] },
  }, more || {});
}
const governance = { id: "g", by: OP, vouched: true, body: { kind: "Installed", package: "Governance",
  sidebar: [{ section: "Governance", entries: [{ label: "Policies", kind: "Policy" }] }] } };
const base = { id: "b", by: OP, vouched: true, body: { kind: "Installed", package: "Base" } };
const planted = { id: "x", by: "someone", vouched: false, body: { kind: "Installed", package: "Evil", sidebar: [{ section: "Evil", entries: [{ label: "X", kind: "X" }] }] } };
const packages = { id: "p", by: OP, vouched: true, body: { kind: "Collection", name: "Packages" } };

// ── A person in two groups, A and B; four packages installed over Base and Shell ──────────────────────────────────────────
const ME = "me";
function installed(id, name, uses, entries, types, audience) {
  return [
    { id: id, by: OP, vouched: true, body: { kind: "Installed", package: name, release: name + "@1.0.0", audience: audience,
      sidebar: entries.length ? [{ section: name, entries: entries }] : undefined } },
    { id: "r-" + id, by: OP, vouched: true, body: { kind: "PackageRelease", package: name, uses: uses, types: types || [] } },
  ];
}
// Base 0 and Shell 1 list nothing; Documents 2 lists nothing; Cards and People 2; Shop 3
const PACKAGES = [
  installed("i-base", "Base", {}, [], ["Installed"]), installed("i-shell", "Shell", { Base: "^1.0" }, [{ label: "Waiting", reads: "waiting", fixed: true, under: "spaces" },
    { label: "Shared", reads: "shared", fixed: true, hide_empty: true, under: "spaces" }, { label: "Settings", reads: "settings", fixed: true, last: true }]),
  installed("i-shop", "Shop", { Cards: "^1.0", People: "^1.0" }, [{ label: "Orders", kind: "Card" }], [], "everyone"),
  installed("i-people", "People", { Shell: "^1.0" }, [{ label: "People", kind: "Person" }], ["Person"], "everyone"),
  installed("i-cards", "Cards", { Shell: "^1.0" }, [{ label: "Cards", kind: "Card", under: "spaces" }], ["Card"], "everyone"),
  installed("i-docs", "Documents", { Shell: "^1.0" }, [], ["Document"], "everyone"),
  installed("i-notes", "Notes", { Shell: "^1.0" }, [{ label: "Notes", kind: "Note" }], ["Note"]),   // declares no audience
  [{ id: "i-aud", by: OP, vouched: true, body: { kind: "Installed", package: "Audiences", release: "Audiences@1.0.0",
     audiences: [{ name: "Note takers", id: "aud-notes", gets: ["Notes"] }] } },
   { id: "r-i-aud", by: OP, vouched: true, body: { kind: "PackageRelease", package: "Audiences", uses: { Base: "^1.0" }, types: [] } }],
];
let asked = null;                                                                   // what own() was asked for, last
function world(pinFacts, pinLinks, extra) {
  const records = { "collection:packages": packages };
  PACKAGES.forEach(function (pair) { records["installed:" + pair[0].body.package] = pair[0]; records["release:" + pair[0].body.release] = pair[1] });
  records["page:1"] = { id: "page-1", by: ME, body: { kind: "Document", name: "Plan" } };
  records["page:2"] = { id: "page-2", by: ME, body: { kind: "Card", title: "Launch" } };
  records["page:3"] = { id: "page-3", by: ME, body: { kind: "Card", title: "Old" }, facts: [{ by: OP, body: { kind: "substrate", stage: "substrate" } }] };
  records["page:4"] = { id: "page-4", by: ME, body: { kind: "Orphan", name: "Stray" } };
  records["group:S"] = { id: "S", by: ME, body: { kind: "Group", sign_ins: true } };     // a group made by the person
  records["group:T"] = { id: "T", by: OP, body: { kind: "Group", sign_ins: true } };     // a group made by someone else
  const pins = { id: "pins", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: pinFacts,
                 links: pinLinks.map(function (l) { return Object.assign({ by: ME }, l) }) };
  const waitingOn = [{ id: "w1", group: "A" }, { id: "w2", group: "B" }];      // the core's index: one record from each group
  return brainOf(records, { p: PACKAGES.map(function (pair) { return pair[0].id }) }, Object.assign({
    whoami: async function () { return { caller: ME, groups: [{ id: "A", body: { kind: "Group", name: "Larkfield" } }, { id: "B", body: { kind: "Group", name: "Beta" } }] } },
    own: async function (key, opts) { asked = opts; return key === PINS_KEY ? pins : null },
    waiting: async function () { return { count: waitingOn.length } },
    shared: async function () { return { count: 0 } },
  }, extra || {}));
}
const fact = function (body, by) { return { by: by || ME, body: body } };
// every entry but Settings, which is always last and is checked on its own below
const labels = function (model) { return model.entries.filter(function (e) { return e.list !== "settings" }).map(function (e) { return e.label }) };

// ── A tiny document, so drawing runs in node and every word drawn can be checked ──────────────────────────────────────────
function fakeDoc() {
  function node(tag) {
    return { tag: tag, kids: [], attrs: {}, className: "", textContent: "",
      appendChild: function (k) { this.kids.push(k); return k }, setAttribute: function (k, v) { this.attrs[k] = v } };
  }
  return { createElement: node };
}
function words(n) { return [n.textContent].filter(Boolean).concat(...n.kids.map(words)) }

(async function () {
  // ── The installed packages ──────────────────────────────────────────────────────────────
  const records = { "collection:packages": packages, "installed:governance": governance, "installed:base": base, "planted": planted };
  const listed = await readSidebar(brainOf(records, { p: ["g", "b", "x"] }));
  check("sidebar: an installed package is listed with its sections", listed.length === 1 && listed[0].name === "Governance"
        && listed[0].sections[0].entries[0].kind === "Policy", listed);
  check("sidebar: a package that draws nothing is not listed", !listed.some(function (p) { return p.name === "Base" }));
  check("sidebar: an Installed record the operator did not write is ignored", !listed.some(function (p) { return p.name === "Evil" }));
  const notTheirs = Object.assign({}, records, { "collection:packages": Object.assign({}, packages, { by: "someone" }) });
  check("sidebar: a Packages collection the operator did not write lists nothing", (await readSidebar(brainOf(notTheirs, { p: ["g"] }))).length === 0);

  // ── The current group ─────────────────────────────────────────────────────────────────────────────────────────────────
  let model = await sidebar(world([], []));
  check("group: with no choice made, the first group whoami lists", model.group.id === "A" && model.groups.length === 2, model.group);

  // ── The kinds installed: known only when every release was read and vouched ─────────────────────────────────────────────
  check("kinds: with every release read, the model holds the kinds and says they are whole", model.types_whole === true && model.types.includes("Card"), model.types);
  const unread = world([], []), byKey = unread.byKey;
  unread.byKey = async function (key) { return key === "release:Cards@1.0.0" ? null : byKey(key) };
  delete unread.releases;
  const partial = await sidebar(unread);
  check("kinds: with a release not read, the model says the kinds are not whole", partial.types_whole === false && !partial.types.includes("Card"), partial.types);
  model = await sidebar(world([fact({ kind: "current_group", group: "B" }), fact({ kind: "current_group", group: "A" })], []));
  check("group: the newest current_group fact on their Pins", model.group.id === "B", model.group);
  model = await sidebar(world([fact({ kind: "current_group", group: "C" }), fact({ kind: "current_group", group: "B" })], []));
  check("group: a group whoami no longer lists does not count: back to the first group, not an older choice", model.group.id === "A", model.group);
  model = await sidebar(world([fact({ kind: "current_group", group: "B" }, "someone")], []));
  check("group: a fact someone else wrote on their Pins does not count", model.group.id === "A", model.group);
  check("group: its name is the group's own", model.groups.map(function (g) { return g.name }).join() === "Larkfield,Beta");

  // ── sidebar(): fixed, then shown in layer order, then pins ────────────────────────────────────────────────────────────
  model = await sidebar(world([], []));
  const last = model.entries[model.entries.length - 1];
  check("settings: always the last entry, fixed", last.label === "Settings" && last.pin === "fixed" && last.list === "settings");
  let fixedSettings = false; try { unpinOps("p", last, model) } catch (e) { fixedSettings = true }
  check("settings: cannot be unpinned", fixedSettings);
  check("theme: none stored is the system's", model.theme === "system" && themeOf(null, "me") === "system");
  check("theme: the newest theme fact the person wrote", themeOf({ facts: [{ by: "me", body: { kind: "theme", theme: "dark" } },
        { by: "me", body: { kind: "theme", theme: "light" } }] }, "me") === "dark");
  check("theme: one someone else wrote, or no theme, does not count", themeOf({ facts: [{ by: "them", body: { kind: "theme", theme: "dark" } }] }, "me") === "system"
        && themeOf({ facts: [{ by: "me", body: { kind: "theme", theme: "blue" } }] }, "me") === "system");
  const onPins = themeOps("p1", "dark"), fresh = themeOps(null, "light");
  check("theme: a press is one fact on Pins", onPins.length === 1 && onPins[0].node === "p1" && onPins[0].body.kind === "theme" && onPins[0].body.theme === "dark");
  check("theme: with no Pins yet, Pins is made in the same batch", fresh.length === 2 && fresh[0].key === PINS_KEY && fresh[0].as === "pins" && fresh[1].node === "pins");
  let badTheme = false; try { themeOps("p1", "blue") } catch (e) { badTheme = true }
  check("theme: only light, dark or system", badTheme && PIN_FACTS.indexOf("theme") >= 0);
  check("sidebar: Waiting first, fixed", model.entries[0].label === "Waiting" && model.entries[0].pin === "fixed");
  check("sidebar: the packages whose package.py says audience everyone, in layer order (Cards, People at 2; Shop at 3); Notes declares none",
        labels(model).join() === "Waiting,Cards,People,Orders", labels(model));
  check("sidebar: two groups: Waiting counts what waits in both", model.entries[0].count === 2, model.entries[0]);
  const inB = await sidebar(world([fact({ kind: "current_group", group: "B" })], []));
  check("sidebar: two groups: switched to B, the same packages (everyone means every group); Waiting still counts both",
        labels(inB).join() === "Waiting,Cards,People,Orders" && inB.entries[0].count === 2, labels(inB));
  check("sidebar: Shared is left out while empty", !labels(model).includes("Shared"));
  const sharedSome = await sidebar(world([], [], { shared: async function () { return { count: 3 } } }));
  check("sidebar: Shared listed when not empty, fixed, after Waiting", labels(sharedSome)[1] === "Shared"
        && sharedSome.entries[1].count === 3 && sharedSome.entries[1].pin === "fixed");
  const unknown = await sidebar(world([], [], { waiting: async function () { return null }, shared: async function () { return null } }));
  check("sidebar: a fixed count the core does not serve is not listed (Waiting, Shared)",
        !unknown.entries.some(function (e) { return e.list === "waiting" || e.list === "shared" }), unknown.entries);
  const member = await sidebar(world([], [], { joined: async function () { return ["aud-notes"] } }));
  check("sidebar: a package with no audience of its own lists for a person In an audience that gets it",
        labels(member).join() === "Waiting,Cards,People,Notes,Orders" || labels(member).indexOf("Notes") > 0, labels(member));
  const outsider = await sidebar(world([], [], { joined: async function () { return ["other"] } }));
  check("sidebar: and not for anyone outside it", labels(outsider).indexOf("Notes") < 0, labels(outsider));
  const today = await sidebar(world([], [], { waiting: async function () { return null }, shared: async function () { return null } }));
  check("sidebar: Waiting and Shared not served: the packages, then Settings",
        today.entries.map(function (e) { return e.label }).join() === "Cards,People,Orders,Settings", today.entries);
  const alone = await sidebar(world([], [], { whoami: async function () { return { caller: ME, groups: [] } } }));
  check("sidebar: someone in no group still gets what is for everyone", labels(alone).join() === "Waiting,Cards,People,Orders" && alone.group === null, labels(alone));
  check("sidebar: order is fixed, shown, pins, then the last fixed ones", model.entries[model.entries.length - 1].label === "Settings" && model.entries[0].label === "Waiting", model.entries.map(function (e) { return e.label }));
  const usrc = require("fs").readFileSync(require("path").join(__dirname, "../ui/sidebar.js"), "utf8").replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, "");
  check("sidebar.js names no entry label: Waiting, Shared, Settings and the rest come from the Installed records",
        !/["'](Waiting|Shared|Settings|People|Persons|Orgs|Tasks|Docs)["']/.test(usrc) && !/LABELS\.(waiting|shared|settings)/.test(usrc));

  check("sidebar: layers worked out over every package, those that list nothing included (Cards, People 2; Shop 3)",
        model.entries.filter(function (e) { return e.pin === "shown" }).map(function (e) { return e.label + e.layer }).join() === "Cards2,People2,Orders3",
        model.entries.map(function (e) { return e.label + e.layer }));
  check("sidebar: Pins is read with only the kinds of its state, so other facts never push it out of the window",
        asked && JSON.stringify(asked.fact_kinds) === JSON.stringify(["current_group", "pin_order", "unpinned", "theme", "use", "workspace", "dropped_pins", "placed", "brand_name", "brand_name_saved", "onboard"]), asked);

  const hidden = await sidebar(world([fact({ kind: "unpinned", entries: ["People:Person"] })], []));
  check("sidebar: an unpinned shown entry is left out, and listed as unpinned",
        labels(hidden).join() === "Waiting,Cards,Orders" && hidden.unpinned[0].label === "People", labels(hidden));
  const back = await sidebar(world([fact({ kind: "unpinned", entries: [] }), fact({ kind: "unpinned", entries: ["People:Person"] })], []));
  check("sidebar: shown again, the newest unpinned fact is the whole state", labels(back).includes("People"));
  const sameKind = await sidebar(world([fact({ kind: "unpinned", entries: ["Shop:Card"] })], []));
  check("sidebar: an entry is hidden by its package and Type: hiding Shop's Orders keeps Cards' Cards, of the same Type",
        labels(sameKind).join() === "Waiting,Cards,People" && sameKind.unpinned.map(function (e) { return e.label }).join() === "Orders", labels(sameKind));
  const badHide = await sidebar(world([fact({ kind: "unpinned", entries: "People:Person" })], []));
  check("sidebar: an unpinned fact that is no list hides nothing", labels(badHide).join() === "Waiting,Cards,People,Orders");

  const pinLinks = [{ id: "page-1", kind: IN, dir: "out" }, { id: "page-2", kind: IN, dir: "out" }, { id: "gone", kind: IN, dir: "out" },
                    { id: "page-1", kind: 103, dir: "out" }];
  const pinned = await sidebar(world([], pinLinks));
  check("pins: after the shown entries, each with its page's own name", labels(pinned).slice(-2).join() === "Plan,Launch"
        && pinned.entries.slice(-3, -1).every(function (e) { return e.pin === "pinned" }), labels(pinned));
  check("pins: a pin they can no longer read is left out", !pinned.entries.some(function (e) { return e.id === "gone" }));
  const ordered = await sidebar(world([fact({ kind: "pin_order", order: ["page-2", "gone", "page-1"] })], pinLinks));
  check("pins: in the order of the newest pin_order fact", labels(ordered).slice(-2).join() === "Launch,Plan", labels(ordered));
  const unpinnedPage = await sidebar(world([fact({ kind: "pin_order", order: ["page-2", "page-1"] })], pinLinks.slice(0, 1)));
  check("pins: an order naming a page no longer pinned leaves it out", labels(unpinnedPage).slice(-1).join() === "Plan", labels(unpinnedPage));
  const twice = await sidebar(world([fact({ kind: "pin_order", order: ["page-1", "page-1", "page-2"] })], pinLinks));
  check("pins: a page an order names twice is drawn once", labels(twice).slice(-2).join() === "Plan,Launch", labels(twice));
  const notList = await sidebar(world([fact({ kind: "pin_order", order: "page-2" })], pinLinks));
  check("pins: an order that is no list is ignored, and the pins still draw", labels(notList).slice(-2).join() === "Plan,Launch", labels(notList));
  const theirs = await sidebar(world([], [{ id: "page-1", kind: IN, dir: "out", by: "someone" }, { id: "page-2", kind: IN, dir: "out" }]));
  check("pins: a pin link someone else made does not count", labels(theirs).slice(-1).join() === "Launch" && !labels(theirs).includes("Plan"), labels(theirs));
  const notDrawn = await sidebar(world([], [{ id: "page-3", kind: IN, dir: "out" }, { id: "page-4", kind: IN, dir: "out" }, { id: "page-2", kind: IN, dir: "out" }]));
  check("pins: a substrate page and one no installed Type owns are left out", labels(notDrawn).slice(-1).join() === "Launch"
        && !labels(notDrawn).includes("Old") && !labels(notDrawn).includes("Stray"), labels(notDrawn));

  // ── whoami as the core answers it: each group's body as the stored JSON text; over MCP the caller is `person` ─────────────
  const coreWho = { caller: ME, node: { body: "{\"kind\":\"Person\"}", rev: 1 }, space: [],
                    groups: [{ id: "A", body: "{\"kind\": \"Group\", \"name\": \"Larkfield\"}" }, { id: "B", body: "{\"kind\":\"Group\",\"name\":\"Beta\"}" }, { id: "C", body: null }] };
  const http = await sidebar(world([fact({ kind: "current_group", group: "B" })], [], { whoami: async function () { return coreWho } }));
  check("whoami (HTTP): group names read from the stored JSON text; an unreadable group's name is missing",
        http.groups.map(function (g) { return g.name }).join() === "Larkfield,Beta," && http.groups[2].name === null, http.groups);
  check("whoami (HTTP): the caller's own facts count", http.group.id === "B", http.group);
  const mcpWho = { host: "h", brain: "core", person: ME, user: ME, name: null, groups: coreWho.groups, operator: false };
  const mcp = await sidebar(world([fact({ kind: "current_group", group: "B" })], [], { whoami: async function () { return mcpWho } }));
  check("whoami (MCP): no caller field, so the person is the caller", mcp.group.id === "B" && mcp.groups[0].name === "Larkfield", mcp.group);

  // ── one Pins over a person's sign-ins: the group marked sign_ins: true ──────────────────────────────
  {
    const SIGN = { id: "S", body: "{\"kind\":\"Group\",\"name\":\"Me · all sign-ins\",\"sign_ins\":true}" }, who2 = async function () { return { caller: ME, groups: [SIGN, { id: "A", body: { kind: "Group", name: "Larkfield" } }] } };
    const groupPins = (links, facts) => ({ id: "gp", rev: 1, body: { kind: "Collection", name: "Pins" }, facts: facts || [], links: links.map(function (l) { return Object.assign({ dir: "out", kind: IN, by: "other-sign-in" }, l) }) });
    let spaceAsked = null;
    const both = await sidebar(world([fact({ kind: "theme", theme: "dark" })], [{ dir: "out", kind: IN, id: "page-1" }], { whoami: who2,
      inSpace: async function (key, space) { spaceAsked = [key, space]; return groupPins([{ id: "page-2" }], [fact({ kind: "pin_order", order: ["page-2"] }, "other-sign-in")]) } }));
    check("sign-ins: their Pins are read in the group's key space", JSON.stringify(spaceAsked) === JSON.stringify([PINS_KEY, "S"]), spaceAsked);
    check("sign-ins: pins from the group's Pins, written by another sign-in, and this sign-in's own from before, together",
          both.entries.filter(function (e) { return e.pin === "pinned" }).map(function (e) { return e.id }).join() === "page-2,page-1", both.entries);
    check("sign-ins: writes go to the group's Pins", both.pins === "gp");
    check("sign-ins: what only this sign-in held is moved over once: its pin (left off its own Pins) and its theme, not what the group has",
          JSON.stringify(both.carry) === JSON.stringify([{ op: "link", src: "gp", dst: "page-1", kind: IN }, { op: "unlink", src: "pins", dst: "page-1", kind: IN }, { op: "fact", node: "gp", body: { kind: "theme", theme: "dark" }, source: "panel" }]), both.carry);
    check("sign-ins: an unpin ends every link the page has: the group's, and this sign-in's own",
          JSON.stringify(unpinOps(both.pins, both.entries.filter(function (e) { return e.id === "page-1" })[0], both)) === JSON.stringify([{ op: "unlink", src: "pins", dst: "page-1", kind: IN }, { op: "fact", node: "gp", body: { kind: "dropped_pins", ids: ["page-1"] }, source: "panel" }]));
    const fresh = await sidebar(world([], [{ dir: "out", kind: IN, id: "page-1" }], { whoami: who2, inSpace: async function () { return null } }));
    check("sign-ins, no group Pins yet: made in the group's key space with the carry, and the first press makes it there too",
          fresh.carry[0].space === "S" && fresh.carry[0].as === "pins" && fresh.carry[1].src === "pins" && JSON.stringify(pinOps(fresh.pins, "page-9")[0].space) === "\"S\"", fresh.carry);
    // two sign-ins both pinned page-1; A unpins it (the group's Pins says it was dropped); B loads: it stays unpinned
    const un = unpinOps(both.pins, both.entries.filter(function (e) { return e.id === "page-2" })[0], both);
    check("sign-ins: unpin also says, on the group's Pins, the page was dropped", JSON.stringify(un[un.length - 1].body) === JSON.stringify({ kind: "dropped_pins", ids: ["page-2"] }), un);
    const bLoads = await sidebar(world([], [{ dir: "out", kind: IN, id: "page-1" }], { whoami: who2,
      inSpace: async function () { return groupPins([], [fact({ kind: "dropped_pins", ids: ["page-1"] }, "other-sign-in")]) } }));
    check("sign-ins: one unpinned it, the other loads: it stays unpinned, and leaves the other's own Pins",
          !bLoads.entries.some(function (e) { return e.id === "page-1" }) && JSON.stringify(bLoads.carry) === JSON.stringify([{ op: "unlink", src: "pins", dst: "page-1", kind: IN }]), [bLoads.entries.map(function (e) { return e.id }), bLoads.carry]);
    const again = pinOps(bLoads.pins, "page-1", bLoads);
    check("sign-ins: pinned again, it is no longer dropped", again.length === 2 && JSON.stringify(again[1].body) === JSON.stringify({ kind: "dropped_pins", ids: [] }), again);
    const TEAM = { id: "T", body: "{\"kind\":\"Group\",\"name\":\"Team\",\"sign_ins\":true}" };
    let teamAsked = null;
    const team = await sidebar(world([], [{ dir: "out", kind: IN, id: "page-1" }], { whoami: async function () { return { caller: ME, groups: [TEAM] } },
      inSpace: async function (key, space) { teamAsked = space; return null } }));
    check("sign-ins: a group pages.js does not find: their own Pins, nothing read or carried elsewhere",
          teamAsked === null && team.pins === "pins" && team.carry === null, [teamAsked, team.pins, team.carry]);
    const lone = await sidebar(world([], [], {}));
    check("no sign-ins group: the person's own Pins, as before, and nothing to carry", lone.pins === "pins" && lone.carry === null);
  }

  const none = await sidebar(world([], [], { own: async function () { return null } }));
  check("pins: none made yet: no pins, and nothing to switch on", none.pins === null && labels(none).join() === "Waiting,Cards,People,Orders");

  // ── What a press sends ────────────────────────────────────────────────────────────────────────────────────────────────
  check("press: the first press makes their Pins at their own key", startOps()[0].key === PINS_KEY && startOps()[0].body.name === "Pins");
  check("press: pin links Pins to the page with Base's In", JSON.stringify(pinOps("pins", "page-1")) === JSON.stringify([{ op: "link", src: "pins", dst: "page-1", kind: 133 }]));
  check("press: a first pin, with no Pins yet, makes them in the same batch and links from them",
        JSON.stringify(pinOps(null, "page-1")) === JSON.stringify([{ as: "pins", op: "node", key: PINS_KEY, body: { kind: "Collection", name: "Pins", shape: "Collection/1" } }, { op: "link", src: "pins", dst: "page-1", kind: 133 }]));
  // the person's own order: one list of shown entries and pinned pages; fixed entries and More keep their places
  {
    const E = [{ label: "Waiting", pin: "fixed", package: "Shell", list: "waiting" }, { label: "Meetings", pin: "shown", package: "Meetings", kind: "Meeting", section: "Calls" },
               { label: "Plans", pin: "shown", package: "Plan", kind: "WorkPlan", section: "Plan" }, { label: "Old", pin: "shown", package: "X", kind: "Old", more: true },
               { label: "Page", pin: "pinned", id: "p1" }, { label: "Settings", pin: "fixed", package: "Shell", list: "settings" }];
    const pinsOnly = applyOrder(E, ["p1"]);
    check("order: a list of pinned ids alone is the pins' order, as before: nothing moves", !pinsOnly.ordered && pinsOnly.entries === E);
    const o = applyOrder(E, ["p1", "Plan:WorkPlan"]);
    check("order: the person's order leads; an item they never placed follows in its place; fixed and More stay put",
          o.ordered && o.entries.map(function (e) { return e.label }).join() === "Waiting,Page,Plans,Meetings,Old,Settings");
    check("order: one list, so no package headings", o.entries.every(function (e) { return e.section === undefined }) && E[1].section === "Calls");
    check("order: what a move writes lists every item once, pinned pages by id", JSON.stringify(orderOf({ entries: o.entries })) === JSON.stringify(["p1", "Plan:WorkPlan", "Meetings:Meeting"]));
    check("order: a first move, with no Pins yet, makes them in the same batch", moveOps(null, ["a"])[0].as === "pins" && moveOps(null, ["a"])[1].node === "pins");
  }
  check("press: unpin of a pinned page ends the link", unpinOps("pins", { pin: "pinned", id: "page-1" })[0].op === "unlink");
  const orders = { pin: "shown", label: "Orders", kind: "Card", package: "Shop" };
  check("press: unpin of a shown entry writes the whole hidden list again, keyed by package and Type",
        JSON.stringify(unpinOps("pins", orders, { hidden: ["People:Person"] })[0].body) === JSON.stringify({ kind: "unpinned", entries: ["People:Person", "Shop:Card"] }));
  check("press: show takes it out of the list", JSON.stringify(showOps("pins", orders, { hidden: ["People:Person", "Shop:Card"] })[0].body.entries) === JSON.stringify(["People:Person"]));
  check("press: a fixed entry cannot be unpinned", await refused(function () { return unpinOps("pins", model.entries[0]) }));
  check("press: move writes each id once; move and switch are facts on their Pins",
        JSON.stringify(moveOps("pins", ["a", "b", "a"])[0].body.order) === JSON.stringify(["a", "b"])
        && [moveOps("pins", ["a"]), switchOps("pins", "B")].every(function (ops) { return ops.length === 1 && ops[0].op === "fact" && ops[0].node === "pins" }));

  // ── Board ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const shop = { name: "Shop", field: "stage", stages: { lead: { kind: "active", start: true }, won: { kind: "final" }, lost: { kind: "final" } } };
  const kinds = { "kind:Card": { id: "k", by: OP, vouched: true, body: { kind: "Kind", name: "Card", base: { flow: shop } } },
                  "kind:Fake": { id: "f", by: "someone", vouched: false, body: { kind: "Kind", name: "Fake", base: { flow: shop } } } };
  const flow = await readFlow(brainOf(kinds, {}), "Card");
  check("board: the stages come from the Type's Kind/2 base.flow", flow && Object.keys(flow.stages).join() === "lead,won,lost");
  check("board: a Kind the operator did not write gives no stages", (await readFlow(brainOf(kinds, {}), "Fake")) === null);
  const board = boardModel({ kind: "Card", items: [{ id: "1", name: "Larkfield", stage: "won" }, { id: "2", name: "Beta", stage: "lead" },
                                                    { id: "3", name: "Odd", stage: "maybe" }], empty: "None" }, flow);
  check("board: one column per stage, in the Flow's order", board.columns.slice(0, 3).map(function (c) { return c.stage }).join() === "lead,won,lost");
  check("board: each record in its own stage", board.columns[0].items[0].name === "Beta" && board.columns[1].items[0].name === "Larkfield");
  check("board: a stage the Flow does not list goes under the missing mark", board.columns[3].stage === null && board.columns[3].items[0].name === "Odd");
  const drawn = words(drawBoard(fakeDoc(), board));
  check("board: draws only the data, the page's own empty word and the missing mark",
        drawn.every(function (w) { return ["lead", "won", "lost", "Larkfield", "Beta", "Odd", "None", MISSING].includes(w) }), drawn);
  check("board: no Flow, no columns: one missing mark", words(drawBoard(fakeDoc(), boardModel({ kind: "Card", items: [] }, null))).join() === MISSING);
  const odd = words(drawBoard(fakeDoc(), boardModel({ kind: "Card", items: [{ id: { x: 1 }, name: { first: "A" }, stage: "lead" }, { id: "9", name: 42, stage: "won" }] }, flow)));
  check("board: a name that is no text draws the missing mark, never [object Object]", odd.includes(MISSING) && odd.includes("42")
        && !odd.some(function (w) { return /object/.test(w) }), odd);
  const items = [{ id: "c1", name: "Live", stage: "lead" }, { id: "c2", name: "Old", stage: "lead" }, { id: "c3", name: "Hidden", stage: "lead" },
                 { id: "c4", name: "Other", stage: "lead" }];
  const cardBrain = brainOf({ a: { id: "c1", body: "{\"kind\":\"Card\"}" }, b: { id: "c2", body: { kind: "Card" }, facts: [{ by: OP, body: { kind: "substrate", stage: "substrate" } }] },
                              d: { id: "c4", body: { kind: "Person" } } }, {});
  const kept = await drawableItems(cardBrain, "Card", items, new Set([OP]));
  check("board: only items the person may see, of its Type, and not substrate", kept.map(function (i) { return i.name }).join() === "Live", kept);

  // ── Tally ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const byStage = tallyModel({ kind: "Card", by: "stage", rows: [{ key: "won", count: 2, sum: 5000, unit: "EUR" }, { key: "lead", count: 7 }] }, flow);
  check("tally: by stage, in the Flow's order", byStage.rows.map(function (r) { return r.key }).join() === "lead,won,lost");
  check("tally: a stage the core gave no row for is missing, never 0", byStage.rows[2].count === null && byStage.rows[2].sum === null);
  check("tally: a sum the core did not give is missing", byStage.rows[0].sum === null && byStage.rows[0].count === 7);
  const moved = tallyModel({ by: "moved", rows: [{ key: "2026-Q4", count: 3, sum: "12" }, { key: "2026-Q3", count: 1 }] }, null);
  check("tally: by when a move was made, in the core's order", moved.rows.map(function (r) { return r.key }).join() === "2026-Q4,2026-Q3");
  check("tally: a value that is no number is missing, never read as one", moved.rows[0].sum === null);
  const two = tallyModel({ kind: "Card", by: "stage", rows: [{ key: "won", count: 2, sum: 5000, unit: "EUR" }, { key: "won", count: 1, sum: 300, unit: "USD" }] }, flow);
  check("tally: a stage with sums in two currencies keeps a row for each", two.rows.map(function (r) { return r.key + (r.unit || "") }).join() === "lead,wonEUR,wonUSD,lost",
        two.rows);
  const oddRow = words(drawTally(fakeDoc(), tallyModel({ by: "moved", rows: [{ key: { q: 4 }, count: 1, unit: { c: "EUR" } }] }, null)));
  check("tally: a key or unit that is no text draws the missing mark, never [object Object]", !oddRow.some(function (w) { return /object/.test(w) }), oddRow);
  const table = words(drawTally(fakeDoc(), byStage));
  check("tally: draws no total, only the core's rows", table.length === 2 + 3 * 3 && !table.includes("12,007"), table);
  check("tally: only its labels, the data and the missing mark",
        table.every(function (w) { return [LABELS.count, LABELS.sum, "lead", "won", "lost", "7", "2", "5,000 EUR", MISSING].includes(w) }), table);

  // ── The sidebar drawn ─────────────────────────────────────────────────────────────────────────────────────────────────
  const nav = words(drawSidebar(fakeDoc(), ordered));
  check("draw: the sidebar holds its labels, group names, entries and counts only",
        nav.every(function (w) { return ["Waiting", "2", "Cards", "People", "Shop", "Orders", "Launch", "Plan", "Settings", LABELS.pinned_section, LABELS.prim_meetings, LABELS.prim_crm, LABELS.prim_spaces, LABELS.prim_wiki, LABELS.overview_home, LABELS.activity].includes(w) }), nav);
  check("draw: the pinned pages under a Pinned heading of their own", nav.indexOf(LABELS.pinned_section) === nav.indexOf("Launch") - 1, nav);

  const noCount = words(drawSidebar(fakeDoc(), Object.assign({}, ordered, { entries: [{ label: "Waiting", pin: "fixed", package: "Shell", list: "waiting", count: null, under: "spaces" }, { label: "Shared", pin: "fixed", package: "Shell", list: "shared", under: "spaces" }] }), { active: "Shell:waiting" }));   // folded under Spaces: drawn while current
  check("draw: a missing count draws nothing, never the missing mark", noCount.indexOf(MISSING) < 0 && noCount.indexOf("Waiting") >= 0, noCount);
  const swOf = function (n) { return n.kids.filter(function (c) { return c.className === "shell-group" }) };
  check("draw: no Group switcher, even with two groups", swOf(drawSidebar(fakeDoc(), ordered)).length === 0);
  const actW = drawSidebar(fakeDoc(), ordered, { active: "Shell:waiting" });
  const cur = []; (function walk(n) { n.kids.forEach(function (c) { if (c.attrs["aria-current"] === "page") cur.push(c); walk(c) }) })(actW);
  check("draw: active \"Shell:waiting\" marks its primitive (Spaces) and the Waiting entry under it, and only them",
        cur.length === 2 && cur[0].attrs["data-prim"] === "spaces" && cur[1].attrs["data-fold-key"] === "Shell:waiting", cur.length);
  // ── Labels ────────────────────────────────────────────────────────────────────────────────────────────────────────────
  check("labels: each is one or two English words", Object.keys(LABELS).filter(function (k) { return ["claude_code", "codex_cli"].indexOf(k) < 0 }).map(function (k) { return LABELS[k] }).every(function (l) {   // but for the names of two programs
    // a count's template ({n} jobs, +{n} later) is its words around the number; a contraction (Can't) is one word
    const w = String(l).replace(/^\+?\{n\} /, "").replace(/ \{n\}$/, "");
    return /^([A-Z][a-z']+|[A-Z]{2,4})( [a-z]+)?$/.test(w) || (w !== l && /^[a-z]+$/.test(w)) }), LABELS);

  // ── Which records a page may draw ─────────────────────────────────────────────────────────────────────────────────────
  const owned = ownedKinds([{ name: "Policy" }]);
  const installers = new Set([OP]);
  const policy = { body: { kind: "Policy" }, facts: [] };
  check("drawable: a record of an owned kind with no substrate fact is drawn", isDrawable(policy, owned, installers));
  check("drawable: an unowned record is not drawn", !isDrawable({ body: { kind: "Orphan" } }, owned, installers));
  const misfit = { body: { kind: "Policy" }, facts: [{ by: OP, body: { kind: "substrate", stage: "substrate" } }] };
  check("drawable: a misfit is not drawn", !isDrawable(misfit, owned, installers));
  const rebuilt = { body: { kind: "Policy" }, facts: [{ by: OP, body: { kind: "substrate", stage: "elaborated" } }] };
  check("drawable: a rebuilt record waiting for deletion is not drawn", !isDrawable(rebuilt, owned, installers));
  const forged = { body: { kind: "Policy" }, facts: [{ by: "agent", body: { kind: "substrate", stage: "substrate" } }] };
  check("drawable: a substrate fact not written by the install is ignored", isDrawable(forged, owned, installers));

  process.exit(failed ? 1 : 0);
})();
