/* Shell · the sidebar, worked out each time it is drawn: sidebar(brain).

   1. The fixed entries: Waiting (what waits on the viewer, across all their groups) and Shared (what is shared with them that
      none of their groups sees, listed while not empty). Both are counts the core keeps; the Shell counts nothing itself.
   2. The shown entries of the packages whose package.py audience reaches the viewer ("everyone", or an audience the viewer is in), in layer order, leaving out those the viewer unpinned.
   3. The viewer's pins, in their order, leaving out any page they can no longer read or that is not drawable (drawable.js).
   4. Settings, always last: the Shell's own page, the viewer's theme (light, dark, or the system's), kept on Pins.

   Where it comes from. Every installed package has one Installed record, which the install writes and files in the Packages
   collection; it says what the package lists (sidebar: sections of entries). Only records the operator wrote count: anyone may
   write a record of kind Installed. A package's layer is read from its release (one more than the highest layer it uses), worked
   out over every installed package, those that list nothing included.
   The viewer's own state is one Collection they own, Pins, at their own key (package.py says what it holds). Each piece of state
   is the newest fact of its kind, and Pins is read with only those kinds, so unrelated facts never push it out of the window.
   The current group counts only while whoami still lists that group: membership is read, never kept. A pin counts only when
   the viewer made its link; a fact only when the viewer wrote it.

   brain is what the panel may read, as the viewer looking:
     brain.operator()            -> the operator's id
     brain.whoami()              -> the core's answer: {caller | person, groups: [{id, body}]}, a body as stored (JSON text) or parsed
     brain.byKey(key)            -> {id, by, vouched, body} of the operator's record at that key, or null
     brain.members(id)           -> [record id] filed in that collection
     brain.byId(id)              -> {id, by, vouched, body, facts}, or null when the viewer may not see it
     brain.own(key, {fact_kinds}) -> {id, rev, body, facts (newest first, only those kinds), links: [{id, kind, dir, by}]} of the
                                    person's record at their own key, or null
     brain.joined()              -> [Group id] the viewer is a member of (their audiences among them), or null where it cannot be read
     brain.waiting()             -> {count} waiting on the viewer across all their groups, or null where the core does not keep it
     brain.shared()              -> {count} shared with them that none of their groups sees, or null likewise
   Nothing here writes; the ops a press sends are below.
*/

const PINS_KEY = "shell:pins";
const LINK_GLYPH = ["M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7", "M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"];   // the page bar's presses, 24-unit
const REFRESH_GLYPH = ["M21 12a9 9 0 1 1-2.64-6.36", "M21 3v6h-6"];
const PIN_GLYPH = ["M12 17v5", "M9 4h6l-1 7 3 3v3H7v-3l3-3z"];   // an upright pushpin, 24-unit
const FRAME = "Shell";       // the package that draws the frame: its own fixed entries are always available
const COUNTED = ["waiting", "shared"];   // the reads that are counts the core keeps; settings is the Shell's own page
const IN = 133;              // Base's In: membership of a Collection; it passes no sight, so a pin never widens what one reads
// the product mark, one path, drawn in the text colour
const BRAND_MARK = "M657.89 367.455L760.118 308.797C767.782 304.399 777.56 307.047 781.958 314.712L822.422 385.232C826.82 392.897 824.172 402.675 816.507 407.073L714.28 465.73C603.946 529.039 466 451.575 462.625 324.414L459.376 201.997C459.142 193.164 466.113 185.813 474.946 185.579L556.222 183.422C565.056 183.187 572.407 190.158 572.641 198.991L575.89 321.407C576.99 362.842 621.938 388.083 657.89 367.455ZM316.544 465.963L214.632 406.759C206.991 402.321 204.395 392.528 208.834 384.888L249.674 314.585C254.113 306.944 263.905 304.348 271.546 308.787L373.459 367.99C483.452 431.887 485.34 590.083 376.902 656.587L272.511 720.609C264.978 725.229 255.127 722.867 250.507 715.334L208.001 646.026C203.381 638.493 205.742 628.641 213.275 624.022L317.666 560C353 538.33 352.385 486.783 316.544 465.963ZM556.237 845.957C565.073 845.981 572.256 838.837 572.279 830L572.594 712.14C572.705 670.69 617.039 644.384 653.472 664.149L761.112 722.544C768.879 726.757 778.592 723.877 782.806 716.109L821.575 644.644C825.789 636.876 822.908 627.164 815.141 622.95L707.501 564.556C595.688 503.898 459.63 584.63 459.29 711.837L459.975 829.697C458.952 838.534 466.096 845.716 474.932 845.74L556.237 845.957Z";
const PIN_FACTS = ["current_group", "pin_order", "unpinned", "theme", "use", "workspace", "dropped_pins", "placed", "brand_name", "brand_name_saved", "onboard"];
const ROLES = ["founder", "sales", "success", "other"];   // the viewer's role, asked when they name their workspace
const USES = ["workspace", "api", "both"];   // what the user set the app up for

function shellLabels() {
  return (typeof module !== "undefined" ? require("./words.js") : { shellWords: shellWords }).shellWords();   // the compiled words (words.js)
}

function shellDrawable() {
  return typeof module !== "undefined" ? require("./drawable.js") : { isDrawable: isDrawable };
}

// a body as the core stores it is JSON text; a read may hand it on parsed. Anything else is no body.
// the caller's id, as either whoami answer names it
function callerOf(who) { return who.caller || who.person }
function bodyOf(body) {
  if (typeof body === "string") {
    try { body = JSON.parse(body) } catch (e) { return null }
  }
  return body && typeof body === "object" && !Array.isArray(body) ? body : null;
}

// a workspace with a look of its own, read from the viewer's current group: its body's shell = {brand: {name, logo}, prims: [primitive
// id], top: [{t, st?, label?}], packages: [package name], slug: <DNS label>}, each optional and apart. A brand needs its name (the tab
// says it); its logo is a picture stored here (/v1/bytes/<id>, or a bare picture id) or a file this Shell serves (/faces/<name>.svg),
// never another site's, else none. prims: which of the Shell's own primitives are drawn, in the Shell's order. top: each a Type (and a
// stage) as a link may carry them (host.js TYPE, STAGE), at most TOP_MOST; it takes the primitives' place. packages: whose entries the
// sidebar draws (a view, not sight: the core's grants still decide what the viewer reads). slug (subdomain, its old name, still read): the
// name a page asks for this group's workspace by (slugHints). No shell, or none of the five valid: null, and the frame is drawn exactly as
// it is for everyone else
const TOP_TYPE = /^[A-Z][A-Za-z0-9]{0,63}$/, TOP_STAGE = /^[a-z][a-z0-9_]{0,40}$/, TOP_MOST = 12;
function picOf(v) {
  let u = typeof v === "string" ? v.trim() : "";
  if (/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(u)) u = "/v1/bytes/" + u;
  if (/^\/faces\/[a-z0-9][a-z0-9-]{0,62}\.svg$/.test(u)) return u;   // a file this Shell serves (ui/faces/<name>.svg)
  return /^\/v1\/bytes\/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(u) ? u : null;   // this brain's own bytes only: no other site is fetched
}
function frameOf(body) {
  const s = bodyOf((bodyOf(body) || {}).shell), b = s && bodyOf(s.brand);
  if (!s) return null;
  const name = b && typeof b.name === "string" ? b.name.trim().slice(0, 80) : "";
  const top = (Array.isArray(s.top) ? s.top : []).filter(function (x) {
    return bodyOf(x) && typeof x.t === "string" && TOP_TYPE.test(x.t) && (x.st == null || (typeof x.st === "string" && TOP_STAGE.test(x.st)));
  }).slice(0, TOP_MOST).map(function (x) {
    const o = { t: x.t }; if (x.st != null) o.st = x.st;
    if (typeof x.label === "string" && x.label.trim()) o.label = x.label.trim().slice(0, 80);
    return o;
  });
  const pk = Array.isArray(s.packages) ? stringList(s.packages.filter(function (p) { return typeof p === "string" && p && p.length <= 64 })) : null;
  const pr = Array.isArray(s.prims) ? PRIMS.map(function (p) { return p.id }).filter(function (id) { return s.prims.indexOf(id) >= 0 }) : null;
  const sd = slugOf(s.slug) || slugOf(s.subdomain);
  const out = { brand: name ? { name: name, logo: picOf(b.logo) } : null, prims: pr && pr.length ? pr : null, top: top.length ? top : null, packages: pk && pk.length ? pk : null, slug: sd };
  return out.brand || out.prims || out.top || out.packages || out.slug ? out : null;
}
// a route of the brain or of this Shell (its files and folders), never a workspace's slug
const NOT_SLUG = ["v1", "api", "mcp", "panel", "oauth", "auth", "login", "signin", "signout", "join", "static", "assets", "bytes",
  "health", "readyz", "docs", "admin", "settings", "ws", "p", "t", "o", "app", "icons", "contracts", "fx", "import", "faces"];
const WS_KEPT = "shell:ws";   // the tab's pick (sessionStorage), so a link with no slug (?t=...) stays in that workspace
function slugOf(v) {
  const s = typeof v === "string" ? v.trim().toLowerCase() : "";
  return /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(s) && NOT_SLUG.indexOf(s) < 0 ? s : null;
}
// where the page names a workspace, first to last: its path's first segment (/larkfield), ?ws=<slug>, its host's first label when the
// host has more than one and is no IP address (larkfield.localhost), then the tab's last pick. Read on the page only: a test or a
// server has no location. hintsOf says which hint is the host's (a face is never picked by it)
function hintsOf() {
  const out = [];
  try {
    const loc = typeof location !== "undefined" && location ? location : null;
    if (loc) {
      out.push({ slug: slugOf(String(loc.pathname || "").split("/")[1] || "") });
      try { out.push({ slug: slugOf(new URLSearchParams(String(loc.search || "")).get("ws") || "") }) } catch (e) {}
      const h = String(loc.hostname || ""), parts = h.split(".");
      if (parts.length > 1 && !/^[\d.]+$/.test(h)) out.push({ slug: slugOf(parts[0]), host: true });
    }
    // the tab's pick holds only on a page reached from this site (a link, a switch, a reload of one): an address typed, a bookmark or
    // another site's link starts with no pick, and forgets it, so the root address shows the default look
    if (typeof sessionStorage !== "undefined" && sessionStorage) {
      if (keptHere || cameFromHere() || reloaded()) out.push({ slug: slugOf(sessionStorage.getItem(WS_KEPT) || "") });
      else if (!out.some(function (x) { return x.slug && !x.host })) sessionStorage.removeItem(WS_KEPT);
    }
  } catch (e) {}
  return out.filter(function (x) { return x.slug });
}
// this page itself kept the tab's pick (wsOf): the sidebar drawn again in it, after the address became /?t=..., keeps that pick
let keptHere = false;
// this page is a reload (the browser's own navigation entry): a reload of /?t=... after a typed /<slug> keeps the tab's pick
function reloaded() {
  try {
    const n = typeof performance !== "undefined" && performance && typeof performance.getEntriesByType === "function" ? performance.getEntriesByType("navigation")[0] : null;
    return !!n && n.type === "reload";
  } catch (e) { return false }
}
function cameFromHere() {
  try {
    const r = typeof document !== "undefined" && document ? String(document.referrer || "") : "";
    return !!r && typeof location !== "undefined" && !!location && new URL(r).origin === location.origin;
  } catch (e) { return false }
}
function slugHints() { return hintsOf().map(function (x) { return x.slug }) }
// a face: the look an address asks for, the same for whoever is signed in: its brand, its prims or top, and whose packages are drawn, as
// frameOf reads a group's shell; never sight, never a press. Read from the Shell's catalog (its faces part) and nowhere else, so its
// source is this one function; a slug the catalog has no face for, or a reserved one: none
function faceFor(slug) {
  const s = slugOf(slug), cat = typeof module !== "undefined" ? require("./catalog.js") : typeof shellCatalog !== "undefined" ? shellCatalog : null;
  const f = s && cat && typeof cat.face === "function" ? cat.face(s) : null, fr = f ? frameOf({ shell: f }) : null;
  return fr && fr.brand ? Object.assign(fr, { slug: s }) : null;
}
// the viewer's workspace: the first hint that names a face (faceFor; not the host's) or the slug of one of their own groups (the first
// such group), a face ahead of a group for one slug, kept for the tab; none: the current group's. {id, frame, face?}: a face has no group,
// so no group's switches
function wsOf(who, pins, caller) {
  const gs = ((who && who.groups) || []).map(function (g) { return { id: String(g.id), frame: frameOf(g.body) } });
  let g = null;
  hintsOf().some(function (h) {
    const f = h.host ? null : faceFor(h.slug);
    g = f ? { id: null, frame: f, face: h.slug } : gs.filter(function (x) { return x.frame && x.frame.slug === h.slug })[0] || null;
    if (g) try { if (typeof sessionStorage !== "undefined" && sessionStorage) { sessionStorage.setItem(WS_KEPT, h.slug); keptHere = true } } catch (e) {}
    return !!g;
  });
  if (g && g.face) return g;
  g = g || currentGroup(pins, caller, gs);
  return { id: g ? g.id : null, frame: g ? g.frame : null };
}
// ── The viewer's own account ──
// a normal account's Delete is confirmed on this page with its own email and done when due, with Cancel until then; a test-marked one is
// gone within seconds. Each ask goes from this site with its cookie: body undefined, a GET; null, a POST with no body (the sign-in door
// reads none); an object, a POST of it. -> {status, json}; status 0 when it could not be asked
const ACCOUNT_DOOR = "/api/auth/";
async function accountAsk(fetchFn, path, body) {
  if (typeof fetchFn !== "function") return { status: 0, json: null };
  try {
    const r = await fetchFn(ACCOUNT_DOOR + path, body === undefined ? { credentials: "same-origin" }
      : body === null ? { method: "POST", credentials: "same-origin" }
      : { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    let j = null; try { j = await r.json() } catch (e) {}
    return { status: r.status, json: j };
  } catch (e) { return { status: 0, json: null } }
}
// the two asks that change an account, each naming the viewer the page was drawn for: the session is a cookie every tab shares, so the
// core refuses when it is someone else's by then. No person known: no path, so nothing is asked
function deletePath(act, who) {
  if (!PERSON_ID.test(String(who || "").toLowerCase())) return null;
  const e = "expect=" + String(who).toLowerCase();
  return act === "start" ? "delete?confirm=delete&" + e : act === "cancel" ? "delete/cancel?" + e : null;
}
// who the page was loaded for, against who the session is now (a fresh whoami each time). same: that person's id, or null when it is
// anyone else or unanswered (nothing goes out then); changed: true only when someone else answered
function sessionGuard(brain) {
  const read = function (f) { return Promise.resolve().then(function () { return brain && typeof brain[f] === "function" ? brain[f]() : null })
    .then(function (w) { return w ? String(callerOf(w) || "").toLowerCase() : "" }, function () { return "" }) };
  const loaded = read("whoami"), both = function () { return Promise.all([loaded, read("freshWhoami")]) };
  return { same: function () { return both().then(function (p) { return p[0] && p[0] === p[1] ? p[0] : null }) },
           changed: function () { return both().then(function (p) { return !!(p[0] && p[1] && p[0] !== p[1]) }) } };
}
// the delete route's answer -> {state, due, test, marker}, else null (no such route, or an answer that does not fit): then nothing shows.
// test: this account is marked for a fast delete (the core's “fast”); marker: this viewer may mark test users
function deleteStateOf(x, who) {   // who: whom it was asked for; an answer that names anyone else, or no one, shows nothing
  const j = x && x.status === 200 ? x.json : null;
  if (!j || !PERSON_ID.test(String(who || "").toLowerCase()) || String(j.person || "").toLowerCase() !== String(who).toLowerCase()) return null;
  if (!j || typeof j !== "object" || ["none", "pending", "deleting"].indexOf(j.state) < 0) return null;
  return { state: j.state, due: typeof j.due_at === "string" ? j.due_at : null, test: j.fast === true, marker: j.marker === true };
}
// the marker's own record of their test users: key fast-delete on their own Person, {kind: "FastDelete", persons: [ids]}; the core trusts
// it only while the marker wrote its current revision. A /nodes?key read -> {id, rev, raw, ids}, or {none: true} when there is none
const FAST_KEY = "fast-delete", PERSON_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
function fastOf(a) {
  const n = a && Array.isArray(a.nodes) ? a.nodes[0] : null;
  if (!n) return { none: true, ids: [] };
  let b = n.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (e) { b = null }
  const raw = b && Array.isArray(b.persons) ? b.persons : [];
  const ids = raw.map(function (p) { return String(p || "").toLowerCase() }).filter(function (p, i, all) { return PERSON_ID.test(p) && all.indexOf(p) === i });
  return { id: String(n.id), rev: n.rev, raw: raw, ids: ids };
}
// the write that makes that record say `persons`: its first write, else an edit of it at the revision just read (a newer one is refused)
function fastOps(rec, ids) {
  const body = { kind: "FastDelete", persons: ids };
  if (!rec || rec.none || !rec.id) return [{ op: "node", key: FAST_KEY, body: body }];
  return [{ op: "edit", id: rec.id, rev: rec.rev, set: { persons: ids } }];
}
// a refusal in the core's own words, else its status
function accountWhy(x) {
  const j = x && x.json;
  const w = j && typeof j === "object" ? (j.reason || j.detail || j.error) : null;
  return typeof w === "string" && w ? w.slice(0, 200) : String(x && x.status || "");
}
// ── A test user (the core's test door: POST /api/auth/test/new, /back, /delete) ─────────────────────────────────────
// this tab is signed in as a test user when its own node holds the fact it wrote on itself when it was made: {kind: "test-account",
// test: true, owner, n}, source signin, by itself (no whoami field says it). -> its id, else null
const TEST_FACT = "test-account", TEST_SAID = "shell:test-said";
function testUserOf(me, facts) { return testOwnerOf(me, facts) ? String(me) : null }
function testOwnerOf(me, facts) {   // whose test user it is, else null
  const f0 = me && (facts || []).filter(function (f) {
    const b = f && bodyOf(f.body);
    return !!b && b.kind === TEST_FACT && b.test === true && typeof b.owner === "string" && b.owner !== String(me) && typeof b.n === "string"
      && String(f.by) === String(me) && f.source === "signin";
  })[0];
  return f0 ? bodyOf(f0.body).owner : null;
}
async function testWho(brain) {   // -> {id, owner} in a test user, else null
  if (!brain || typeof brain.whoami !== "function" || typeof brain.factsOf !== "function") return null;
  try { const who = await brain.whoami(), me = who && callerOf(who), o = me ? testOwnerOf(me, await brain.factsOf([String(me)], [TEST_FACT], 5)) : null; return o ? { id: String(me), owner: o } : null } catch (e) { return null }
}
async function testUser(brain) { const t = await testWho(brain); return t && t.id }
// where a switch lands: the tab's face or workspace (the slug the tab keeps, wsOf), else the root. The engine names no slug
function keptPick() {   // the tab's remembered pick (a face or one of the viewer's own groups, wsOf): its name, or null
  let s = null;
  try { if (typeof sessionStorage !== "undefined" && sessionStorage) s = slugOf(sessionStorage.getItem(WS_KEPT) || "") } catch (e) {}
  return s || null;
}
function homeAddress() { const s = keptPick(); return s ? "/" + s : "/" }
// each press is the door's steps in order, from this site with its cookie: try (a new test user), back (the owner again), again
// (back, then delete that test user, which runs only from the owner's own session, then a new one), stop (back, then delete it),
// drop (delete one of the owner's own, from their own session: Settings). -> {go: the address to load,
// why?} or {why}: the door's own words, else its status. Once back, the tab is the owner's own, so it is loaded whatever follows.
// A new one carries the tab's remembered pick as its landing (?landing=<name>), which the core keeps as its first address; no pick,
// no query. The name is the tab's own, never one the engine holds
const TEST_STEPS = { "try": ["new"], "back": ["back"], "again": ["back", "delete", "new"], "stop": ["back", "delete"], "drop": ["delete"] };
// Who must be signed in for each step: whoever the page was loaded for (the door's check, host.js testStep), and once back, owner, whose
// session “back” returns to: a step after it runs as no one else. A session that is someone else's by then sends nothing
async function testPress(what, fetchFn, id, owner) {
  let backed = false;
  for (const s of TEST_STEPS[what] || []) {
    const pick = s === "new" ? keptPick() : null;
    const path = "/api/auth/test/" + s + (s === "delete" ? "?person=" + encodeURIComponent(String(id || "")) : pick ? "?landing=" + encodeURIComponent(pick) : "");
    let r = null, j = null;
    try {
      r = await fetchFn(path, { method: "POST", credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } }, backed ? String(owner || "") : undefined);
      j = await Promise.resolve(r.json()).catch(function () { return null });
    } catch (e) { r = null; if (e && e.message === "the session changed") j = { error: e.message } }
    if (r && (r.status === (s === "new" ? 201 : 200) || (s === "delete" && r.status === 404))) {
      if (s !== "back") continue;
      backed = true;   // who the door says it went back to: anyone but the owner, and nothing after it runs
      if (owner && j && j.person != null && String(j.person).toLowerCase() !== String(owner).toLowerCase()) return { go: homeAddress(), why: "the session changed" };
      continue;
    }   // 404: already gone
    if (s === "back" && r && r.status === 401) return { go: homeAddress() };   // no owner to go back to: the door signed the tab out
    const why = j && typeof j.error === "string" && j.error.trim() ? j.error.trim().slice(0, 200) : r ? String(r.status) : "offline";
    return backed ? { go: homeAddress(), why: why } : { why: why };
  }
  return { go: homeAddress() };
}

// which packages a workspace has on: every installed one, or its shell.packages when it names them; then its workspace_packages facts
// (SetWorkspacePackages), oldest first: only makes the set those, on adds, off takes out. always (the lowest layer's and the frame's) are
// on whatever a fact says. -> {on, off}: installed names
function packagesOn(names, start, facts, always) {
  let on = new Set(Array.isArray(start) ? start : names);
  (facts || []).slice().reverse().forEach(function (f) {   // the core lists facts newest first
    const b = f && bodyOf(f.body); if (!b || b.kind !== "workspace_packages") return;
    if (stringList(b.only).length) on = new Set(stringList(b.only));
    stringList(b.on).forEach(function (n) { on.add(n) });
    stringList(b.off).forEach(function (n) { on.delete(n) });
  });
  (always || []).forEach(function (n) { on.add(n) });
  return { on: names.filter(function (n) { return on.has(n) }), off: names.filter(function (n) { return !on.has(n) }) };
}
// one group's switches, for its record page (host.js packagesPart): every installed package, those on, and those never off
async function packageSwitches(brain, id) {
  const [installed, rec, facts] = await Promise.all([readInstalled(brain), brain.byId(id),
    typeof brain.workspaceFacts === "function" ? brain.workspaceFacts(id) : []]);
  const releases = await releasesOf(brain, installed), names = installed.map(function (p) { return p.name });
  const always = names.filter(function (n) { return releases.layer[n] === 0 || n === FRAME }), fr = frameOf(rec && rec.body);
  const sw = packagesOn(names, fr && fr.packages, facts, always);
  return { names: names, on: sw.on, always: always };
}

// ── The installed packages ────────────────────────────────────────────────────────────────────────────────────────────

// every Installed record the operator wrote, those that list nothing included
async function readInstalled(brain) {
  const [operator, packages] = await Promise.all([brain.operator(), brain.byKey("collection:packages")]);
  if (!isOperators(packages, operator)) return [];

  const ids = await brain.members(packages.id);
  if (brain.releasesAhead) brain.releasesAhead(ids);                  // their releases read beside them, not after (host.js)
  const records = await Promise.all(ids.map(function (id) { return brain.byId(id) }));   // read at once
  const installed = [];
  for (const record of records) {
    if (!isOperators(record, operator) || !bodyOf(record.body) || bodyOf(record.body).kind !== "Installed") continue;
    installed.push(packageEntry(record));
  }
  return installed.sort(function (a, b) { return String(a.name).localeCompare(String(b.name)) });
}

// the packages that list something
async function readSidebar(brain) {
  return (await readInstalled(brain)).filter(function (pkg) { return pkg.sections.length });
}

function isOperators(record, operator) {
  return Boolean(record && record.vouched === true && String(record.by) === String(operator));
}

function packageEntry(record) {
  const body = bodyOf(record.body);
  return {
    id: record.id,
    name: body.package,
    release: body.release,
    audience: body.audience,
    audiences: (Array.isArray(body.audiences) ? body.audiences : []).filter(function (a) { return a && a.id && Array.isArray(a.gets) }),
    sections: (Array.isArray(body.sidebar) ? body.sidebar : []).map(function (section) {
      return { title: section.section, entries: Array.isArray(section.entries) ? section.entries : [] };
    }),
  };
}

// each package's layer and the Types its release owns, read from the releases of every installed package: Base's layer is 0,
// every other one more than the highest it uses; null when a release is missing, so that package goes last
async function releasesOf(brain, installed) {
  const operator = await brain.operator();
  const uses = {}, types = [], owner = {};
  let whole = true;                                                   // every installed package's release read and vouched
  const keys = installed.map(function (pkg) { return "release:" + pkg.release });
  const read = brain.releases ? await brain.releases(keys)            // in one read, two fields each (host.js)
    : await Promise.all(keys.map(function (key) { return brain.byKey(key) }));   // read at once
  for (let i = 0; i < installed.length; i++) {
    const pkg = installed[i], release = read[i];
    const body = isOperators(release, operator) ? bodyOf(release.body) : null;
    uses[pkg.name] = body ? Object.keys(body.uses || {}) : null;
    if (!body) whole = false;
    if (body && Array.isArray(body.types)) body.types.forEach(function (t) { types.push({ name: t }); owner[t] = pkg.name });
  }
  const layer = {};
  function of(name, seen) {
    if (name in layer) return layer[name];
    if (!(name in uses) || uses[name] === null || seen.indexOf(name) >= 0) return null;
    let top = -1;
    for (const used of uses[name]) {
      const l = of(used, seen.concat([name]));
      if (l === null) return (layer[name] = null);                  // a used package not installed, or its release missing
      top = Math.max(top, l);
    }
    return (layer[name] = top + 1);
  }
  for (const pkg of installed) of(pkg.name, []);
  return { layer: layer, types: types, owner: owner, whole: whole };
}

// ── The viewer's own state ────────────────────────────────────────────────────────────────────────────────────────────

// the newest fact of a kind on Pins that the viewer wrote (Pins is theirs alone), or null
function ownFact(pins, caller, kind) {
  return ((pins && pins.facts) || []).find(function (f) {
    return String(f.by) === String(caller) && f.body && f.body.kind === kind;
  }) || null;
}

function stringList(value) {
  return Array.isArray(value) ? value.filter(function (v, i) { return typeof v === "string" && value.indexOf(v) === i }) : [];
}

function currentGroup(pins, caller, groups) {
  const fact = ownFact(pins, caller, "current_group");
  const chosen = fact && groups.find(function (g) { return g.id === String(fact.body.group) });
  return chosen || (groups.length ? groups[0] : null);              // a group they have left no longer counts
}

// the viewer's theme: the newest theme fact they wrote; none, or one not theirs, means the system's
const THEMES = ["light", "dark", "system"];
function useOf(pins, caller) {
  const fact = ownFact(pins, caller, "use");
  return fact && USES.indexOf(fact.body.use) >= 0 ? fact.body.use : null;
}

function workspaceOf(pins, caller) {   // the workspace's name and the viewer's role, or null
  const fact = ownFact(pins, caller, "workspace");
  return fact && typeof fact.body.name === "string" && fact.body.name.trim() ? { name: fact.body.name.trim().slice(0, 80), role: ROLES.indexOf(fact.body.role) >= 0 ? fact.body.role : null } : null;
}

// the viewer's own name for {brand}: the newest brand_name fact they wrote, trimmed; none or blank: none, so the face's brand name stands,
// else the Shell's own. Read where a page says {brand} and in the calls the catalog's brand part names
const BRAND_NAME_MAX = 60;
function brandNameOf(pins, caller) {
  const fact = ownFact(pins, caller, "brand_name"), n = fact && typeof fact.body.name === "string" ? fact.body.name.trim().slice(0, BRAND_NAME_MAX) : "";
  return n || null;
}

// the name last saved where the calls the catalog's brand part names for save keep it (the meetings account's default bot name): the
// newest brand_name_saved fact the viewer wrote, written only after every such call answered
function brandSavedOf(pins, caller) {
  const fact = ownFact(pins, caller, "brand_name_saved");
  return fact && typeof fact.body.name === "string" ? fact.body.name : null;
}

// ── Onboard me ──
// The viewer's own agent fills their brain from their calls, calendar and email, asking their yes for each in its chat. The one job
// onboard_me filed for them, as their Pins keep it ({job, done}); none: not onboarded yet
const RECORD_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
function onboardOf(pins, caller) {
  const fact = ownFact(pins, caller, "onboard"), job = fact && String(fact.body.job || "").toLowerCase();
  return job && RECORD_ID.test(job) ? { job: job, done: fact.body.done === true } : null;
}
// A declared tool's first result id, from its structured response or text fallback.
function toolResultId(j) {
  let o = j && j.structuredContent;
  if (!(o && typeof o === "object") && j && Array.isArray(j.content)) try { o = JSON.parse(String((j.content[0] || {}).text || "")) } catch (e) { o = null }
  const r = o && Array.isArray(o.results) ? o.results[0] : null, id = r && typeof r === "object" ? String(r.id || "").toLowerCase() : "";
  return RECORD_ID.test(id) ? id : "";
}
// the job as its page shows it: waiting (no agent took it yet), working (its agent took it: connected; beats fresh, or none yet),
// asking (no beat for 90 s: an agent waiting on the viewer's answer in its chat cannot beat), stopped (none for 30 min),
// done or failed; said: its newest beat line, summary: its finish line
const ONBOARD_STALE_MS = 90000, ONBOARD_GONE_MS = 1800000;
function onboardState(b, now) {
  const o = { state: "none", said: "", summary: "" };
  if (!b || typeof b !== "object" || !b.stage) return o;
  o.said = String(b.said || ""); o.summary = String(b.summary || "");
  if (b.stage === "waiting") o.state = "waiting";
  else if (b.stage === "claimed") { const t = Date.parse(b.beat || ""); o.state = isNaN(t) || (now - t) <= ONBOARD_STALE_MS ? "working" : (now - t) <= ONBOARD_GONE_MS ? "asking" : "stopped" }
  else if (b.stage === "done") o.state = "done";
  else if (b.stage === "failed" || b.stage === "closed") o.state = "failed";
  return o;
}

function themeOf(pins, caller) {
  const fact = ownFact(pins, caller, "theme");
  return fact && THEMES.indexOf(fact.body.theme) >= 0 ? fact.body.theme : "system";
}

// puts the theme on the page: .shell-dark on the root for dark, and for system while the system is dark (shell.css)
function applyTheme(doc, theme) {
  const win = doc.defaultView, mq = win && win.matchMedia ? win.matchMedia("(prefers-color-scheme: dark)") : null;
  const dark = theme === "dark" || (theme !== "light" && !!(mq && mq.matches));
  doc.documentElement.classList.toggle("shell-dark", dark);
  doc.documentElement.setAttribute("data-theme", THEMES.indexOf(theme) >= 0 ? theme : "system");
}

// what a shown entry is known by: its package and the Type it lists. A label is made from the Type's name and two packages may
// list the same Type, so neither alone stays the same entry.
// "<package>:<reads or kind>": "People:Person", "Shell:waiting"
function entryKey(entry) {
  return entry.package + ":" + (entry.list || entry.kind);
}

function hiddenKeys(pins, caller) {
  const fact = ownFact(pins, caller, "unpinned");
  return fact ? stringList(fact.body.entries) : [];
}

// where the viewer put a package's entry against its package's own place: one placed fact, {main: keys brought out of More, more: keys put
// under More}; an entry named in neither stays where its package puts it
function placedOf(pins, caller) {
  const fact = ownFact(pins, caller, "placed"), b = (fact && fact.body) || {};
  return { main: stringList(b.main), more: stringList(b.more) };
}

function pinnedIds(pins, caller) {
  const linked = stringList(((pins && pins.links) || [])
    .filter(function (l) { return l.dir === "out" && Number(l.kind) === IN && String(l.by) === String(caller) })
    .map(function (l) { return String(l.id) }));
  const order = ownFact(pins, caller, "pin_order");
  const first = stringList(order && order.body.order).filter(function (id) { return linked.indexOf(id) >= 0 });
  return first.concat(linked.filter(function (id) { return first.indexOf(id) < 0 }));
}

// the viewer's own sidebar order: one pin_order fact lists shown entries by package:Type and pinned pages by id, in the order the viewer
// left them. A list with no entry key is the pins' order alone. Fixed entries (Waiting, Settings) and the ones under More keep their
// places
function orderKey(e) { return e.pin === "pinned" ? String(e.id) : entryKey(e) }
function movable(e) { return (e.pin === "shown" && e.more !== true) || e.pin === "pinned" }
function applyOrder(entries, order) {
  order = stringList(order);
  if (!order.some(function (k) { return k.indexOf(":") >= 0 })) return { entries: entries, ordered: false };
  const first = entries.findIndex(movable);
  if (first < 0) return { entries: entries, ordered: false };
  const mv = entries.filter(movable).map(function (e, i) { const r = order.indexOf(orderKey(e)); return { e: e, i: i, r: r < 0 ? Infinity : r } });
  mv.sort(function (a, b) { return a.r - b.r || a.i - b.i });
  const moved = mv.map(function (x) { const c = Object.assign({}, x.e); delete c.section; return c });   // one list: no package headings
  const rest = entries.filter(function (e) { return !movable(e) });
  const out = rest.slice(0, first).concat(moved, rest.slice(first));
  // the entries under More keep the viewer's order among themselves too; one the order does not name stays after, as it was
  const at = [];
  out.forEach(function (e, i) { if (e.pin === "shown" && e.more === true) at.push(i) });
  const ms = at.map(function (i, n) { const r = order.indexOf(entryKey(out[i])); return { e: out[i], n: n, r: r < 0 ? Infinity : r } });
  ms.sort(function (a, b) { return a.r - b.r || a.n - b.n });
  at.forEach(function (i, n) { out[i] = ms[n].e });
  return { entries: out, ordered: true };
}
function orderOf(model) { return (model && model.entries || []).filter(movable).map(orderKey) }

// ── one Pins over a person's sign-ins ──────────────────────────────────────────────────────────────────
// The group the viewer marked as all their sign-ins, as pages.js finds it: their Pins live in its key
// space, so each sign-in reads and writes the same pins, order, theme. A sign-in's own Pins from before is read beside it, and what
// only it holds is carried over once (carry: the writes, which the frame sends); until then nothing it pinned goes missing
function signInsGroup(brain, who) {
  const pages = typeof module !== "undefined" ? require("./pages.js") : typeof shellPages === "object" ? shellPages : null;
  return pages && typeof pages.signIns === "function" ? pages.signIns(brain, who) : Promise.resolve(null);
}
const CARRIED = ["pin_order", "unpinned", "theme", "use", "workspace", "placed"];
function joinPins(mine, shared, caller) {
  const s = shared && shared.pins, g = shared && shared.group, by = function (x) { return String(x.by) === String(caller) };
  const as = function (x) { return Object.assign({}, x, { by: caller }) };   // the group's Pins: any sign-in of theirs wrote it
  const mineLinks = ((mine && mine.links) || []).filter(by), sLinks = ((s && s.links) || []).filter(function (l) { return l.dir === "out" && Number(l.kind) === IN });
  const out = { id: s ? s.id : mine ? mine.id : null, links: sLinks.map(as).concat(mineLinks), facts: ((s && s.facts) || []).map(as).concat(((mine && mine.facts) || []).filter(by)), from: {} };
  out.target = g ? (s ? String(s.id) : { space: g }) : mine ? String(mine.id) : null;
  sLinks.forEach(function (l) { (out.from[String(l.id)] = out.from[String(l.id)] || []).push(String(s.id)) });
  mineLinks.filter(function (l) { return l.dir === "out" && Number(l.kind) === IN }).forEach(function (l) { (out.from[String(l.id)] = out.from[String(l.id)] || []).push(String(mine.id)) });
  out.carry = null; out.shared = !!g;
  const df = ((s && s.facts) || []).filter(function (x) { return x.body && x.body.kind === "dropped_pins" })[0];
  out.dropped = g ? stringList(df && df.body.ids) : [];
  if (g && mine) {
    const have = sLinks.map(function (l) { return String(l.id) }), ref = pinsRef(out.target), items = [];
    // a move: each of this sign-in's own pins goes over (unless the group has it, or a sign-in unpinned it) and leaves its own
    stringList(mineLinks.filter(function (l) { return l.dir === "out" && Number(l.kind) === IN }).map(function (l) { return String(l.id) })).forEach(function (id) {
      if (have.indexOf(id) < 0 && out.dropped.indexOf(id) < 0) items.push({ op: "link", src: ref, dst: id, kind: IN });
      items.push({ op: "unlink", src: String(mine.id), dst: id, kind: IN });
    });
    // what the read shows: the group's pins, never a dropped one held only by this sign-in's own Pins
    out.links = out.links.filter(function (l) { return !(String(l.by) === String(caller) && mineLinks.indexOf(l) >= 0 && out.dropped.indexOf(String(l.id)) >= 0) });
    CARRIED.forEach(function (k) {
      const f = ownFact(mine, caller, k);
      if (f && !((s && s.facts) || []).some(function (x) { return x.body && x.body.kind === k })) items.push({ op: "fact", node: ref, body: f.body, source: SOURCE });
    });
    if (items.length) out.carry = typeof out.target === "string" ? items : [Object.assign({ as: "pins" }, startOps(g)[0])].concat(items);
  }
  return out;
}

// a pinned page with no name of its own, on a device that never opened it: its Type's own word for an untitled one (list_view.untitled, as
// the page itself says it) and its day in the Shell's date locale, never “—”. vw: the Type's list_view, or null (then the kind's own name)
function untitledOf(body, page, vw) {
  let w = null;
  if (vw && typeof vw.untitled === "string") w = vw.untitled;
  else if (vw && vw.untitled && typeof vw.untitled === "object" && vw.untitled.words && typeof vw.untitled.words === "object") {
    const uw = vw.untitled.words[body[vw.untitled.field]]; w = typeof uw === "string" ? uw : typeof vw.untitled.else === "string" ? vw.untitled.else : null;
  }
  if (!w) w = typeof body.kind === "string" ? body.kind : null;
  if (!w) return null;
  const t = Date.parse(String(body.started_at || body.requested_at || body.at || (page && page.at) || ""));
  if (!isFinite(t)) return w;
  let day = null;
  let locale = "en-GB";
  try { locale = (shellLabels().LABELS.dates || {}).locale || locale } catch (e) {}
  try { day = new Date(t).toLocaleDateString(locale, { day: "numeric", month: "short", timeZone: "UTC" }) } catch (e) { day = null }
  return day ? w + " \u00b7 " + day : w;
}

function nameOf(body) {
  body = bodyOf(body);
  if (!body) return null;
  const name = body.name || body.title;
  return typeof name === "string" && name ? name : null;
}

// ── sidebar() ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

// early (optional): called once with the entries alone, as soon as the Installed records' releases are in, before the counts the core
// keeps and the pinned pages. The model it is given is marked early: a page may draw from it; the sidebar itself is drawn from the whole
// model, which follows.
async function sidebar(brain, early) {
  const { isDrawable } = shellDrawable();
  // the viewer, their pins and the Installed records are read at once; nothing waits on another read it does not need
  const whoP = brain.whoami(), mineP = brain.own(PINS_KEY, { fact_kinds: PIN_FACTS });
  // with a sign-ins group: its Pins, in its key space, are every sign-in's own
  const sharedP = whoP.then(function (who) { return signInsGroup(brain, who) }).then(function (g) {
    if (!g || typeof brain.inSpace !== "function") return { group: null, pins: null };
    return brain.inSpace(PINS_KEY, g, { fact_kinds: PIN_FACTS }).then(function (r) { return { group: g, pins: r || null } });
  });
  const pinsP = Promise.all([whoP, mineP, sharedP]).then(function ([who, mine, shared]) { return joinPins(mine, shared, who.caller || who.person) });
  // the pinned pages are read as soon as the viewer and their Pins are, beside the Installed records
  const pagesP = Promise.all([whoP, pinsP]).then(function ([who, pins]) {
    const ids = pinnedIds(pins, who.caller || who.person);
    return Promise.all(ids.map(function (id) { return brain.byId(id) })).then(function (pages) { return { ids: ids, pages: pages } });
  });
  pagesP.catch(function () {});
  // the workspace's group (wsOf) and its switches (its workspace_packages facts), read beside the Installed records, not after them
  const wsP = Promise.all([whoP, pinsP]).then(function ([who, pins]) {
    const ws = wsOf(who, pins, callerOf(who)), none = function () { return Object.assign(ws, { facts: [] }) };
    if (!ws.id || typeof brain.workspaceFacts !== "function") return none();
    return Promise.resolve(brain.workspaceFacts(ws.id)).then(function (f) { return Object.assign(ws, { facts: Array.isArray(f) ? f : [] }) }, none);
  });
  const [who, pins, installed, joined, ws] = await Promise.all([whoP, pinsP, readInstalled(brain), brain.joined ? brain.joined() : null, wsP]);
  const caller = callerOf(who);                           // the HTTP answer names the caller, the MCP one the viewer
  const groups = (who.groups || []).map(function (g) { return { id: String(g.id), name: nameOf(g.body) } });
  const group = currentGroup(pins, caller, groups);
  let frame = ws.frame;   // the look of the viewer's workspace (frameOf), or none

  // every entry and its label come from the Installed records (each package's Entry declarations); none is written here
  const releases = await releasesOf(brain, installed);               // over every package, those that list nothing included
  const layer = releases.layer;
  // the workspace's packages on (packagesOn): only theirs is drawn (a view, never sight: the core still decides what one reads).
  // No shell.packages and no switch: every package, as for everyone; switches alone make a workspace of their own
  const names = installed.map(function (p) { return p.name }), always = names.filter(function (n) { return layer[n] === 0 || n === FRAME });
  const sw = (frame && frame.packages) || ws.facts.length ? packagesOn(names, frame && frame.packages, ws.facts, always) : null;
  if (sw && !frame) frame = { brand: null, prims: null, top: null, packages: null };
  const inView = function (pkg) { return !sw || sw.on.indexOf(pkg.name) >= 0 };
  // available: its package.py says audience "everyone", or an audience the Audiences package declares gets it and the viewer
  // is In that audience. Neither: it lists nothing. The Shell is the frame: its own fixed entries are always available
  const mine = new Set((joined || []).map(String)), viaAudience = new Set();
  installed.forEach(function (pkg) {
    pkg.audiences.forEach(function (a) { if (mine.has(String(a.id))) a.gets.forEach(function (n) { viaAudience.add(n) }) });
  });
  const available = function (pkg) { return pkg.audience === "everyone" || viaAudience.has(pkg.name) };
  const availableAnywhere = function (pkg) { return pkg.name === FRAME || available(pkg) };
  const hidden = hiddenKeys(pins, caller), off = [];
  const counts = {};                                                  // the counts the core keeps, each read once, started at once
  const countOf = function (reads) {
    if (!(reads in counts)) {
      counts[reads] = Promise.resolve(reads === "waiting" ? brain.waiting() : reads === "shared" ? brain.shared() : null)
        .then(function (c) { return c && typeof c.count === "number" ? c.count : null });
      counts[reads].catch(function () {});                           // awaited below, after the early model; its fault is thrown there
    }
    return counts[reads];
  };
  const fixed = [], shown = [], last = [], iconOf = {}, counted = [];
  const ordered = installed.filter(function (pkg) { return pkg.sections.length && availableAnywhere(pkg) })
    .sort(function (a, b) {
      const la = layer[a.name], lb = layer[b.name];
      if (la !== lb) return la === null ? 1 : lb === null ? -1 : la - lb;
      return String(a.name).localeCompare(String(b.name));
    });
  for (const pkg of ordered) {
    for (const section of pkg.sections) {
      for (const entry of section.entries) {
        if (!entry || typeof entry.label !== "string") continue;
        if (entry.kind && entry.icon) iconOf[entry.kind] = entry.icon;
        if (!inView(pkg)) continue;
        if (entry.fixed === true) {
          const one = { label: entry.label, pin: "fixed", package: pkg.name, list: entry.reads, kind: entry.kind, icon: entry.icon, layer: layer[pkg.name] };
          if (typeof entry.under === "string") one.under = entry.under;   // which primitive it folds under (its package's word)
          if (COUNTED.indexOf(entry.reads) >= 0) counted.push({ one: one, p: countOf(entry.reads), hideEmpty: entry.hide_empty === true });
          (entry.last === true ? last : fixed).push(one);
          continue;
        }
        if (!available(pkg)) continue;                                // shown entries: the current group's packages only
        const one = { label: entry.label, pin: "shown", kind: entry.kind, list: entry.reads, icon: entry.icon, package: pkg.name, layer: layer[pkg.name], section: section.title };
        if (Number.isInteger(entry.rank)) one.rank = entry.rank;
        if (typeof entry.under === "string") one.under = entry.under;   // which primitive it folds under (its package's word)
        if (entry.admin === true) one.admin = true;   // an agent or admin page: under More, in a group of its own
        (hidden.indexOf(entryKey(one)) >= 0 ? off : shown).push(one);
      }
    }
  }
  // ranked entries lead, lowest first, as one app with no package headings; the rest keep their packages' order after them
  const ranked = shown.some(function (e) { return e.rank != null });
  if (ranked) shown.forEach(function (e, i) { e.at = i; delete e.section });
  if (ranked) shown.sort(function (a, b) { return (a.rank == null ? 100 : a.rank) - (b.rank == null ? 100 : b.rank) || a.at - b.at });
  // only what matters is in sight: an entry the packages rank past 50, or not at all, is under More
  if (ranked) shown.forEach(function (e) { if (e.rank == null || e.rank > MENU_RANK) e.more = true });
  shown.forEach(function (e) { if (e.admin) e.more = true });   // never in the main list, ranked or not (unless the viewer brings it out)
  const placed = placedOf(pins, caller);
  shown.forEach(function (e) {   // the package's place first (kept, so Reset and a move know it), then the viewer's own
    e.dmore = e.more === true;
    const k = entryKey(e);
    if (placed.main.indexOf(k) >= 0) delete e.more; else if (placed.more.indexOf(k) >= 0) e.more = true;
  });
  if (shown.some(function (e) { return e.more })) {   // under More: the viewer's work first, agents and admin after
    const w = shown.filter(function (e) { return !e.more }), m = shown.filter(function (e) { return e.more });
    shown.length = 0; w.concat(m.filter(function (e) { return !e.admin }), m.filter(function (e) { return e.admin })).forEach(function (e) { shown.push(e) });
  }
  const order = (ownFact(pins, caller, "pin_order") || { body: {} }).body.order;
  // the group's own top: each item is the entry that lists its Type, hidden ones too (the group, not the viewer, says what is there), with
  // that Entry's icon and its label unless the group gives one; a Type no Entry the viewer may see lists is left out
  const pool = shown.concat(off), top = frame && frame.top ? frame.top.map(function (x) {
    const e = pool.filter(function (y) { return y.kind === x.t })[0];
    return e ? Object.assign({ label: e.label, icon: e.icon, key: entryKey(e) }, x) : null;
  }).filter(Boolean) : null;
  // a package switched off: its Types, so its lists and records say so (host.js), and its name, so its contributions are left out
  const offTypes = {}; if (sw) Object.keys(releases.owner).forEach(function (t) { if (sw.off.indexOf(releases.owner[t]) >= 0) offTypes[t] = releases.owner[t] });
  const workspaceFrame = frame ? { frame: { brand: frame.brand, prims: frame.prims, top: top, packages: sw ? sw.on : null, off: sw ? sw.off : [], off_types: offTypes } } : {};   // no workspace: the model has no frame
  const modelOf = function (list) {
    const own = applyOrder(list, order);
    return Object.assign({ pins: pins.target, carry: pins.carry, shared: !!pins.shared, dropped: pins.dropped || [], group: group, groups: groups, entries: own.entries, ordered: own.ordered, unpinned: off, hidden: hidden, placed: placed,
           theme: themeOf(pins, caller), brand_own: brandNameOf(pins, caller), brand_set: !!ownFact(pins, caller, "brand_name"), brand_saved: brandSavedOf(pins, caller), onboard: onboardOf(pins, caller), use: useOf(pins, caller), workspace: workspaceOf(pins, caller), types: releases.types.map(function (t) { return t.name }), types_whole: releases.whole,
           reach: installed.filter(function (pkg) { return availableAnywhere(pkg) && inView(pkg) }).map(function (pkg) { return pkg.name }) }, workspaceFrame);
  };
  if (typeof early === "function") {   // the entries a page needs (its label, link and place), before the counts and pinned pages
    try { early(Object.assign(modelOf(fixed.concat(shown, last)), { early: true })) } catch (e) {}
  }
  // the counted entries: a read the core does not serve is not listed; hide_empty ones are listed while not empty
  const gone = new Set();
  for (const c of counted) {
    c.one.count = await c.p;
    if (c.one.count === null || (c.hideEmpty && c.one.count === 0)) gone.add(c.one);
  }
  const keep = function (list) { const k = list.filter(function (e) { return !gone.has(e) }); list.length = 0; k.forEach(function (e) { list.push(e) }) };
  keep(fixed); keep(last);
  const entries = fixed.concat(shown);

  const owned = new Set(releases.types.map(function (t) { return t.name }));
  const installers = new Set([String(await brain.operator())]);
  // a Type's list_view, read only for a nameless pinned page, and only the operator's own vouched Type
  const views = {};
  const typeView = function (kind) {
    if (typeof kind !== "string" || !kind) return Promise.resolve(null);
    return views[kind] || (views[kind] = Promise.resolve(brain.byKey("type:" + kind)).then(function (t) {
      const b = t && bodyOf(t.body);
      return t && t.vouched && installers.has(String(t.by)) && b && b.kind === "Type" && b.list_view && typeof b.list_view === "object" ? b.list_view : null;
    }, function () { return null }));
  };
  const { ids, pages } = await pagesP;                                 // read at once, listed in pin order
  const pinnedKinds = pages.map(function (p) { const b = p && bodyOf(p.body); return b && typeof b.kind === "string" ? b.kind : null }).filter(Boolean);
  await Promise.all(pinnedKinds.filter(function (k, i) { return pinnedKinds.indexOf(k) === i }).map(typeView));   // each pinned kind's view, read together
  for (let i = 0; i < ids.length; i++) {
    const id = ids[i], page = pages[i];
    const body = page && bodyOf(page.body);
    if (!body || !isDrawable({ body: body, facts: page.facts || [] }, owned, installers)) continue;   // unreadable, or not drawable
    const nm = nameOf(body), tv = await typeView(body.kind), opens = opensOf(tv && tv.opens_as_list, body);
    entries.push(Object.assign({ label: nm, pin: "pinned", id: id, kind: body.kind, icon: iconOf[body.kind] || "default", from: pins.from[id] || [] },
      nm ? {} : { untitled: untitledOf(body, page, tv) },   // its Type's icon
      opens ? { opens: opens } : {}));   // its Type says its records open as a list: that list's route, so its link opens the rows (host.js)
  }
  last.forEach(function (e) { entries.push(e) });                    // the last fixed entries, at the end
  return modelOf(entries);
}

// ── What a press sends, as the viewer ─────────────────────────────────────────────────────────────────────────────────────
// The same writes as the Shell's tools (package.py). Hiding and showing a shown entry write the whole hidden list again, so
// one fact is the state. Two tabs that reorder or hide at once: the last one written counts, and nothing is corrupted.

const SOURCE = "panel";

function startOps(group) {
  const n = { op: "node", key: PINS_KEY, body: { kind: "Collection", name: "Pins", shape: "Collection/1" } };
  if (group) n.space = group;   // the viewer's sign-ins group: one Pins for every sign-in of theirs
  return [n];
}
// pins: the Pins' id; or, none made yet, null (made at the viewer's own key) or {space} (made in their sign-ins group's key
// space). An op on it: as it is, or the Pins made in the same batch first
function onPins(pins, op) {
  if (typeof pins === "string") return [op];
  return [Object.assign({ as: "pins" }, startOps(pins && pins.space)[0]), op];
}
function pinsRef(pins) { return typeof pins === "string" ? pins : "pins" }

// a list page's own pin. A list route: {t: its Type, st: its tab, s: its order, l: the Type's own view (v0..v5)}, each "" when none. The
// engine makes no record of it: the host asks the package that keeps lists for one (opts.pinList, a declared tool) and pins the record it
// answers, as any page
const ROUTE_PARTS = { t: /^[A-Z][A-Za-z0-9]{0,63}$/, st: /^(?:[a-z][a-z0-9_]{0,40})?$/, s: /^(?:-?[a-z][a-z0-9_]{0,63})?$/, l: /^(?:v[0-5])?$/ };
function routeOf(r) {   // {t, st, s, l} with each part a string that fits, t never empty; else null
  if (!r || typeof r !== "object") return null;
  const out = {};
  for (const k of Object.keys(ROUTE_PARTS)) { const v = r[k] == null ? "" : r[k]; if (typeof v !== "string" || !ROUTE_PARTS[k].test(v)) return null; out[k] = v }
  return out.t ? out : null;
}
function listPinOf(p) {   // the host's crumb.pin: {id} a record already made, or {route, name} a list page; anything else: no press
  if (!p || typeof p !== "object") return null;
  if (typeof p.id === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(p.id)) return { id: p.id.toLowerCase() };
  const route = routeOf(p.route), name = typeof p.name === "string" ? p.name.trim().slice(0, 200) : "";
  return route && name ? { route: route, name: name } : null;
}
// a Type's view may say its records open as a list (view.opens_as_list: {type, stage?, sort?, view?, narrows?}, each the name of one
// of the record's own fields): the route those fields of this record name, and whether it is that route itself (exact: its narrows
// field empty or none), or null
const FIELD_NAME = /^[a-z][a-z0-9_]{0,39}$/;
function opensOf(decl, body) {
  if (!decl || typeof decl !== "object" || Array.isArray(decl) || !body) return null;
  const name = function (k) { const f = decl[k]; return typeof f === "string" && FIELD_NAME.test(f) ? f : null };
  const read = function (k) { const f = name(k); return f && typeof body[f] === "string" ? body[f] : "" };
  const route = routeOf({ t: read("type"), st: read("stage"), s: read("sort"), l: read("view") });
  if (!route) return null;
  const n = name("narrows") ? body[name("narrows")] : null;
  route.exact = n == null || n === "" || (Array.isArray(n) ? !n.length : typeof n === "object" && !Object.keys(n).length);
  return route;
}
function sameRoute(a, b) { return !!(a && b) && a.exact === true && a.t === b.t && a.st === b.st && a.s === b.s && a.l === b.l }

function pinOps(pinsId, pageId, model) {   // with no Pins yet, the viewer's Pins is made in the same batch
  const ops = onPins(pinsId, { op: "link", src: pinsRef(pinsId), dst: pageId, kind: IN }), dropped = stringList((model && model.dropped) || []);
  if (dropped.indexOf(pageId) >= 0) ops.push(droppedOp(pinsId, dropped.filter(function (d) { return d !== pageId })));   // pinned again: no longer dropped
  return ops;
}
// a sign-ins group's Pins keeps the pages any sign-in unpinned, so another sign-in's own old pin of one is never carried back
function droppedOp(pinsId, ids) { return { op: "fact", node: pinsRef(pinsId), body: { kind: "dropped_pins", ids: ids }, source: SOURCE } }

function hiddenOps(pinsId, keys) {
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "unpinned", entries: keys }, source: SOURCE });
}

function unpinOps(pinsId, entry, model) {
  if (entry.pin === "fixed") throw new Error("a fixed entry cannot be unpinned");
  if (entry.pin === "pinned") {   // every Pins it is linked from: the sign-ins group's, and the viewer's own one it came over from
    const from = stringList(entry.from && entry.from.length ? entry.from : typeof pinsId === "string" ? [pinsId] : []);
    const ops = from.map(function (src) { return { op: "unlink", src: src, dst: entry.id, kind: IN } });
    if (model && model.shared) ops.push(droppedOp(pinsId, stringList((model.dropped || []).concat([entry.id]))));
    return ops;
  }
  const hidden = stringList((model && model.hidden) || []);
  return hiddenOps(pinsId, hidden.indexOf(entryKey(entry)) >= 0 ? hidden : hidden.concat([entryKey(entry)]));
}

function showOps(pinsId, entry, model) {
  return hiddenOps(pinsId, stringList((model && model.hidden) || []).filter(function (k) { return k !== entryKey(entry) }));
}

function moveOps(pinsId, order) {   // with no Pins yet, the viewer's Pins is made in the same batch
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "pin_order", order: stringList(order) }, source: SOURCE });
}

// the viewer's whole arrangement in one batch: the order (the sidebar's, then More's) and what they moved in or out of More,
// against each entry's own place (dmore); a pinned page always stays in the sidebar. Reset is the same with both lists empty
function arrangeOps(pinsId, main, more, model) {
  const ents = (model && model.entries) || [], byKey = {};
  ents.forEach(function (e) { if (e.pin === "shown") byKey[entryKey(e)] = e });
  main = stringList(main); more = stringList(more).filter(function (k) { return byKey[k] });
  const placed = { main: main.filter(function (k) { return byKey[k] && byKey[k].dmore === true }),
                   more: more.filter(function (k) { return byKey[k].dmore !== true }) };
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "pin_order", order: main.concat(more) }, source: SOURCE })
    .concat([{ op: "fact", node: pinsRef(pinsId), body: { kind: "placed", main: placed.main, more: placed.more }, source: SOURCE }]);
}
function resetOps(pinsId, model) {   // the packages' order and places back; the pinned pages keep the order they had
  const pinned = ((model && model.entries) || []).filter(function (e) { return e.pin === "pinned" }).map(function (e) { return String(e.id) });
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "pin_order", order: pinned }, source: SOURCE })
    .concat([{ op: "fact", node: pinsRef(pinsId), body: { kind: "placed", main: [], more: [] }, source: SOURCE }]);
}
// the same model with one entry hidden, shown again, or (a pinned page) unpinned, at once, before the brain has it: so the switch in Edit
// sidebar moves the row and the sidebar the moment it is pressed; the brain's read, when it comes, draws what it holds
function toggled(model, entry, show) {
  if (!model) return model;
  const k = entryKey(entry), hidden = stringList(model.hidden || []);
  if (entry.pin === "pinned") return Object.assign({}, model, { entries: model.entries.filter(function (e) { return !(e.pin === "pinned" && String(e.id) === String(entry.id)) }) });
  if (!show) return Object.assign({}, model, {
    entries: model.entries.filter(function (e) { return !(e.pin === "shown" && entryKey(e) === k) }),
    unpinned: (model.unpinned || []).filter(function (e) { return entryKey(e) !== k }).concat([Object.assign({}, entry)]),
    hidden: hidden.indexOf(k) >= 0 ? hidden : hidden.concat([k]) });
  const back = Object.assign({}, entry, { pin: "shown" }), ents = model.entries.slice();
  let at = ents.length; while (at > 0 && ents[at - 1].pin === "fixed") at--;   // after the movable entries, before Settings
  ents.splice(at, 0, back);
  return Object.assign({}, model, { entries: ents, unpinned: (model.unpinned || []).filter(function (e) { return entryKey(e) !== k }),
    hidden: hidden.filter(function (x) { return x !== k }) });
}

// the arrangement as two lists of keys: what is in the sidebar (its order) and what is under More (its order)
function arrangement(model) {
  const ents = (model && model.entries) || [];
  return { main: ents.filter(movable).map(orderKey), more: ents.filter(function (e) { return e.pin === "shown" && e.more === true }).map(entryKey) };
}
// the same model with an arrangement applied at once, before the brain has it: each entry where the lists put it, in their order
function rearranged(model, main, more) {
  const inMore = {}; stringList(more).forEach(function (k) { inMore[k] = true });
  const ents = model.entries.map(function (e) {
    if (e.pin !== "shown") return e;
    const c = Object.assign({}, e);
    if (inMore[entryKey(e)]) c.more = true; else if (stringList(main).indexOf(entryKey(e)) >= 0) delete c.more;
    return c;
  });
  return Object.assign({}, model, applyOrder(ents, stringList(main).concat(stringList(more))));
}
// one step up or down across both lists: past the sidebar's end it goes under More, past More's top back in the sidebar; a
// pinned page never goes under More. -> [main, more], or null where it cannot go
function shifted(model, key, by) {
  const a = arrangement(model), seq = a.main.concat(["\u0000"], a.more), i = seq.indexOf(key), j = i + by;
  if (i < 0 || j < 0 || j >= seq.length) return null;
  const t = seq[i]; seq[i] = seq[j]; seq[j] = t;
  const cut = seq.indexOf("\u0000"), main = seq.slice(0, cut), more = seq.slice(cut + 1);
  const pinned = model.entries.some(function (e) { return e.pin === "pinned" && String(e.id) === key });
  if (pinned && more.indexOf(key) >= 0) return null;
  return [main, more];
}

function switchOps(pinsId, groupId) {
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "current_group", group: groupId }, source: SOURCE });
}

// the theme press; with no Pins yet, the viewer's Pins is made in the same batch
function themeOps(pinsId, theme) {
  if (THEMES.indexOf(theme) < 0) throw new Error("theme");
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "theme", theme: theme }, source: SOURCE });
}

// the viewer's own name for {brand}, from Settings; blank clears it (the face's brand name, else the Shell's own, stands again)
function brandNameOps(pinsId, name) {
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "brand_name", name: String(name || "").trim().slice(0, BRAND_NAME_MAX) }, source: SOURCE });
}

function brandSavedOps(pinsId, name) {
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "brand_name_saved", name: String(name || "").slice(0, BRAND_NAME_MAX) }, source: SOURCE });
}

function onboardOps(pinsId, job, done) {
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "onboard", job: String(job), done: !!done }, source: SOURCE });
}

// the use press; with no Pins yet, the viewer's Pins is made in the same batch
function useOps(pinsId, use) {
  if (USES.indexOf(use) < 0) throw new Error("use");
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "use", use: use }, source: SOURCE });
}

// the Name it press: the workspace's name and the viewer's role, one fact
function workspaceOps(pinsId, name, role) {
  const n = String(name || "").trim().slice(0, 80);
  if (!n) throw new Error("name");
  return onPins(pinsId, { op: "fact", node: pinsRef(pinsId), body: { kind: "workspace", name: n, role: ROLES.indexOf(role) >= 0 ? role : "other" }, source: SOURCE });
}

// ── Drawing ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

// opts (all optional): active, the entry shown now (its key, entryKey), marked aria-current; href(entry), a link for an entry. A shown
// entry sits under its package's section label (the Installed record's section). A count shows only when it is a number: a missing count
// draws nothing (the missing mark is for record values, not navigation).
// KEPT_NAMES: a pinned page's own title, kept on this device by its id once it has been shown, so a pinned page whose record has no name
// or title of its own says that title in the sidebar, never “—”. Only a pinned page with no name is kept, never every page viewed, and
// sign-out clears them all
const KEPT_NAMES = "shell.names", KEPT_MOST = 200;
function keptNames(doc) { try { const s = doc.defaultView && doc.defaultView.localStorage; const v = s ? JSON.parse(s.getItem(KEPT_NAMES) || "{}") : {}; return v && typeof v === "object" ? v : {} } catch (e) { return {} } }
function keepName(doc, id, title) {
  if (!id || typeof title !== "string" || !title.trim()) return false;
  try {
    const s = doc.defaultView && doc.defaultView.localStorage; if (!s) return false;
    const v = keptNames(doc), t = title.trim().slice(0, 200); if (v[id] === t) return false;
    delete v[id]; v[id] = t; const ks = Object.keys(v); ks.slice(0, Math.max(0, ks.length - KEPT_MOST)).forEach(function (k) { delete v[k] });
    s.setItem(KEPT_NAMES, JSON.stringify(v)); return true;
  } catch (e) { return false }
}

// The four primitives, top to bottom, each a word of ShellWords (prim_<id>) and one of the Shell's icons. An entry folds under one by its
// own package's word (the Entry's under = "<id>"); an entry with none, or with an id the Shell does not draw, folds under Settings (the
// Shell's own Waiting and Shared say under = "spaces" in its package.py, as any package would). A primitive with nothing under it is
// not drawn
const PRIMS = [{ id: "meetings", icon: "meeting" }, { id: "crm", icon: "people" }, { id: "spaces", icon: "folder" }, { id: "wiki", icon: "doc" }];
const SETTINGS_FOLD = "settings";
function foldOf(entry) {
  if (!entry || entry.pin === "pinned") return null;                       // a pin is the viewer's own: under Pinned
  if (entry.pin === "fixed" && entry.list === "settings") return null;       // Settings itself
  if (PRIMS.some(function (p) { return p.id === entry.under })) return entry.under;
  return SETTINGS_FOLD;
}

const MENU_RANK = 50;
const TRY_GLYPH = ["M8 9.5a3 3 0 1 0 0-6 3 3 0 0 0 0 6z", "M2.5 16.5c0-3 2.5-5 5.5-5s5.5 2 5.5 5", "M15.5 6v5", "M13 8.5h5"];   // a user and a plus: a new test user
const FIND_GLYPH = ["M8.75 14.5a5.75 5.75 0 1 0 0-11.5 5.75 5.75 0 0 0 0 11.5z", "M13 13l4 4"];   // a magnifier, the sidebar icons' stroke

// the entry a primitive links to: its packages' own entries, lowest layer first, then rank; a fixed entry that folds under it
// (the Shell's Waiting under spaces) never leads ahead of the package that owns the primitive
// an entry the packages keep out of sight (more: ranked past 50, unranked, or admin) never leads ahead of one in sight: Spaces
// leads to the viewer's spaces, not to a layer-2 list folded beside it (Older pages, Tasks), whatever the layers say
function leadOf(members) {
  const key = function (e, i) { return [e.pin === "fixed" ? 1 : 0, e.more === true ? 1 : 0, e.layer == null ? Infinity : e.layer, e.rank == null ? 100 : e.rank, i] };
  return members.map(function (e, i) { return { e: e, k: key(e, i) } }).sort(function (a, b) {
    for (let j = 0; j < 5; j++) if (a.k[j] !== b.k[j]) return a.k[j] < b.k[j] ? -1 : 1;
    return 0;
  })[0].e;
}
// a live call's href, drawn only as a same-origin path or query (compose.js hereOf's rule): never another origin or a script
function hereHref(h) { return typeof h === "string" && /^(\?|\/(?![\/\\]))[^\s\\]*$/.test(h) ? h : null }

// a primitive's lists: the switch under its page's title holds them (host.js partsOf), so the sidebar never repeats them under the
// primitive. Those in sight; all out of sight (Wiki's, ranked past 50): all
function partsIn(entries, id) {
  const ms = (entries || []).filter(function (e) { return e.pin === "shown" && e.under === id && (e.kind || e.list) });
  const seen = ms.filter(function (e) { return e.more !== true }), out = seen.length ? seen : ms;
  return out.length > 1 ? out : [];
}

// which of a workspace's top items is the page now: the one whose entry is active; two over one Type (each its own stage): the one
// whose stage the address names, else the first
function topOn(top, active, doc) {
  const ms = (top || []).filter(function (x) { return active != null && x.key === active });
  if (ms.length < 2) return ms[0] || null;
  let st = null; try { st = new URLSearchParams(doc.defaultView.location.search).get("st") } catch (e) {}
  return ms.filter(function (x) { return (x.st || null) === st })[0] || ms[0];
}

function drawSidebar(doc, model, opts) {
  opts = opts || {};
  let kn = null; const keptOf = function (id) { kn = kn || keptNames(doc); return kn[String(id)] };   // read once a draw
  const { LABELS, MISSING } = shellLabels();
  const el = function (tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = typeof text === "string" || typeof text === "number" ? String(text) : MISSING;
    return e;
  };
  const nav = el("nav", "shell-sidebar");


  // the brand at the sidebar's top: the product mark, then its name. A workspace with its own brand: its logo, when it has one, then its
  // name; never the product mark beside another brand's name
  const ws = model.frame || null, own = (ws && ws.brand) || null, top = (ws && ws.top) || null;
  if (own || (LABELS.brand && typeof doc.createElementNS === "function")) {
    const brand = nav.appendChild(el("div", "shell-brand")), logo = own ? picOf(own.logo) : null;
    if (logo) {   // a picture, by its address only (never markup); its name is beside it, so it says nothing itself
      const im = brand.appendChild(el("img", "shell-brand-mark shell-brand-logo"));
      im.setAttribute("src", logo); im.setAttribute("alt", ""); im.setAttribute("referrerpolicy", "no-referrer");
      if (im.addEventListener) im.addEventListener("error", function () { if (im.parentNode) im.parentNode.removeChild(im) });
    } else if (!own) {
      const mk = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
      mk.setAttribute("class", "shell-brand-mark"); mk.setAttribute("viewBox", "160 160 710 710"); mk.setAttribute("aria-hidden", "true");
      const mp = mk.appendChild(doc.createElementNS("http://www.w3.org/2000/svg", "path"));
      mp.setAttribute("fill-rule", "evenodd"); mp.setAttribute("d", BRAND_MARK);
      brand.appendChild(mk);
    }
    brand.appendChild(el("span", "shell-brand-name", own ? own.name : LABELS.brand));
  }
  // the tablet's icon rail hides that row (shell.css); a workspace with its own brand keeps it there: its logo, or its name's first letter
  // on a quiet square, the name as its tooltip
  if (own) {
    const rb = nav.appendChild(el("div", "shell-brand-rail")), rlogo = picOf(own.logo);
    rb.setAttribute("title", own.name);
    const initial = function () {
      const sq = rb.appendChild(el("span", "shell-brand-initial", (Array.from(own.name)[0] || "").toUpperCase()));
      sq.setAttribute("role", "img"); sq.setAttribute("aria-label", own.name);
    };
    if (rlogo) {
      const im = rb.appendChild(el("img", "shell-brand-initial shell-brand-logo"));
      im.setAttribute("src", rlogo); im.setAttribute("alt", own.name); im.setAttribute("referrerpolicy", "no-referrer");
      if (im.addEventListener) im.addEventListener("error", function () { if (im.parentNode) im.parentNode.removeChild(im); initial() });
    } else initial();
  }
  // the four primitives: each links to its first entry (in the viewer's order), current while any entry under it is; the entries under the
  // current one open beneath it (a desktop's; the rail and the phone show the four alone). With the group's own top nothing folds: an
  // entry it does not name is drawn nowhere, under no primitive and not in Settings' fold
  const folded = {}, href = function (e) { return opts.href ? opts.href(e) : null };
  if (!top) model.entries.forEach(function (e) { const f = foldOf(e); if (f) (folded[f] = folded[f] || []).push(e) });
  // a primitive shows what is in sight under it; the lists its packages keep out of sight (more) go to Settings' fold, as long as one in
  // sight stays. All out of sight: all stay
  const away = {};   // entryKey -> the primitive it belongs to (its link still lights that primitive)
  PRIMS.forEach(function (p) {
    const ms = folded[p.id] || [], seen = ms.filter(function (e) { return e.pin === "shown" && e.more !== true });
    if (!seen.length) return;
    const out = ms.filter(function (e) { return e.pin === "shown" && e.more === true });
    if (!out.length) return;
    folded[p.id] = ms.filter(function (e) { return out.indexOf(e) < 0 });
    out.forEach(function (e) { away[entryKey(e)] = p.id });
    folded[SETTINGS_FOLD] = out.concat(folded[SETTINGS_FOLD] || []);
  });
  const curFold = (model.entries.filter(function (e) { return opts.active != null && entryKey(e) === opts.active })[0] || null);
  // packages installed by an older Base say no under at all: every entry then falls to Settings, and opening that fold on each of their
  // pages lists the whole app under Settings. With no under anywhere, Settings stays closed on them; its own page still opens it
  const placed = model.entries.some(function (e) { return typeof e.under === "string" });
  const here = !top && curFold && (placed || foldOf(curFold) !== SETTINGS_FOLD) ? (away[entryKey(curFold)] ? SETTINGS_FOLD : foldOf(curFold)) : null;
  const foldList = function (into, members, ul) {
    ul = ul || into.appendChild(el("ul", "shell-fold"));
    members.forEach(function (e) {
      const li = ul.appendChild(el("li", "shell-fold-item")), h = href(e), a = li.appendChild(el(h ? "a" : "span", "shell-fold-label", e.label));
      if (h) a.setAttribute("href", h);
      li.setAttribute("data-fold-key", entryKey(e));
      if (opts.active != null && entryKey(e) === opts.active) li.setAttribute("aria-current", "page");
      if (e.pin === "fixed" && typeof e.count === "number" && e.count > 0) li.appendChild(el("span", "shell-count", e.count));
    });
    return ul;
  };
  const prims = el("ul", "shell-prims");
  // a workspace's own top in their place: its items, in its order, each a list of one Type (and stage), current on that list and on a
  // record of that Type; the same rows as a primitive's, so a phone's tab bar takes them as it takes the four
  if (top) {
    const on = topOn(top, opts.active, doc);
    top.forEach(function (x) {
      const li = prims.appendChild(el("li", "ni shell-prim")), h = href({ pin: "shown", kind: x.t, stage: x.st, label: x.label });
      li.setAttribute("data-top", x.t);
      const a = li.appendChild(el(h ? "a" : "span", "shell-prim-label"));
      if (h) a.setAttribute("href", h);
      const ic = iconEl(doc, x.icon); if (ic) a.appendChild(ic);
      a.appendChild(el("span", "shell-prim-text", x.label));
      if (x === on) li.setAttribute("aria-current", "page");
    });
  }
  function overviewLink(key) {
    const title = LABELS["overview_" + key];
    if (!title || top || ws && ws.prims || model.use === "api") return;
    const li = prims.appendChild(el("li", "ni shell-prim"));
    const a = li.appendChild(el("a", "shell-prim-label"));
    a.setAttribute("href", "?p=" + key);
    const icon = iconEl(doc, key);
    if (icon) a.appendChild(icon);
    a.appendChild(el("span", "shell-prim-text", title));
    if (opts.active === "Shell:" + key) li.setAttribute("aria-current", "page");
  }
  overviewLink("home");
  if (!top) PRIMS.forEach(function (p) {
    const word = LABELS["prim_" + p.id]; if (!word) return;
    if (ws && ws.prims && ws.prims.indexOf(p.id) < 0) return;   // a workspace's prims: only those, and what folds under another is not drawn
    const members = folded[p.id] || [], h = members.length ? href(leadOf(members)) : null;
    if ((ws || model.entries.length) && (!members.length || (opts.href && !h))) return;   // nothing under it: not drawn; muted only while no list is read yet
    const li = prims.appendChild(el("li", "ni shell-prim"));
    li.setAttribute("data-prim", p.id);
    const a = li.appendChild(el(h ? "a" : "span", h ? "shell-prim-label" : "shell-prim-label shell-prim-empty"));
    if (h) a.setAttribute("href", h); else a.setAttribute("aria-disabled", "true");   // nothing under it yet: muted, no hover
    const ic = iconEl(doc, p.icon); if (ic) a.appendChild(ic);
    a.appendChild(el("span", "shell-prim-text", word));
    if (here === p.id) { li.setAttribute("aria-current", "page"); 
      // only what the page's own switch does not hold (Waiting under Spaces), else nothing under the row
      const tabs = partsIn(model.entries, p.id), rest = members.filter(function (e) { return tabs.indexOf(e) < 0 });
      if (tabs.length ? rest.length : members.length > 1) foldList(li, rest);
    }
  });
  // The phone tabs are drawn from this same list. Preserve a workspace's explicit navigation.
  if (!top && !(ws && ws.prims) && model.use !== "api" && LABELS.activity) {
    const li = prims.appendChild(el("li", "ni shell-prim"));
    const a = li.appendChild(el("a", "shell-prim-label"));
    a.setAttribute("href", "?p=activity");
    const icon = iconEl(doc, "activity");
    if (icon) a.appendChild(icon);
    a.appendChild(el("span", "shell-prim-text", LABELS.activity));
    if (opts.active === "Shell:activity") li.setAttribute("aria-current", "page");
  }
  nav.appendChild(prims);
  // Now: a call going on, only while the frame is told of one (opts.live: {title, href}); the sidebar reads no call itself
  if (opts.live && LABELS.now_section) {
    const now = nav.appendChild(el("div", "shell-now"));
    now.appendChild(el("div", "shell-section-label shell-now-label", LABELS.now_section));
    const lh = hereHref(opts.live.href), a = now.appendChild(el(lh ? "a" : "span", "ni shell-now-item"));
    if (lh) a.setAttribute("href", lh);
    a.appendChild(el("span", "shell-now-title", opts.live.title));
    if (LABELS.live) a.appendChild(el("span", "shell-now-live", LABELS.live));
  }
  const list = el("ul", "shell-entries");
  let last = null;
  // one package's entries alone need no heading of its name
  const sections = model.entries.map(function (e) { return e.section }).filter(function (x, i, a) { return x != null && a.indexOf(x) === i });
  let more = null;   // the rest, folded under More; it opens by itself on one of its own pages
  // the Admin heading only while the admin pages are More's last ones: once the viewer mixes them in, a heading would split them
  const underMore = model.entries.filter(function (e) { return e.more === true });
  const adminLast = underMore.every(function (e, i) { return !e.admin || underMore.slice(i).every(function (x) { return x.admin }) });
  let pinnedHead = false, settingsAt = null;   // Settings' row, and its fold while it is open (Hidden and Edit sidebar end it)
  model.entries.forEach(function (entry) {
    if (foldOf(entry)) return;   // under its primitive, or under Settings
    if (entry.pin === "pinned" && !pinnedHead) {   // the viewer's pins: a heading of their own
      pinnedHead = true; last = "pinned\u0000";
      if (LABELS.pinned_section) list.appendChild(el("li", "shell-section-label shell-pinned-label", LABELS.pinned_section));
    }
    if (entry.pin === "fixed" && entry.list === "settings") { list.appendChild(el("li", "shell-spacer")); last = "fixed\u0000" }   // a flexible spacer, then Settings
    const at = (model.ordered && entry.pin === "pinned" ? "shown" : entry.pin) + "\u0000" + (entry.section == null ? "" : entry.section);   // the viewer's order: one list
    if (entry.section != null && at !== last && sections.length > 1) list.appendChild(el("li", "shell-section-label", entry.section));
    else if (last && last.split("\u0000")[0] !== at.split("\u0000")[0])   // the viewer's pinned pages: a heading of their own, else a rule
      list.appendChild(at.split("\u0000")[0] === "pinned" && LABELS.pinned_section ? el("li", "shell-section-label shell-pinned-label", LABELS.pinned_section) : el("li", "shell-rule"));
    last = at;
    const item = el("li", "shell-entry shell-" + entry.pin);
    item.setAttribute("data-pin", entry.pin);
    if (entry.id) item.setAttribute("data-id", entry.id);
    if (movable(entry)) item.setAttribute("data-key", orderKey(entry));
    else if (entry.pin === "shown") item.setAttribute("data-hide", entryKey(entry));   // under More: no place of its own in the order, but it hides
    if (entry.list) item.setAttribute("data-list", entry.list);
    if (entry.kind) item.setAttribute("data-kind", entry.kind);
    const h = opts.href ? opts.href(entry) : null, lab = el(h ? "a" : "span", "shell-entry-label");
    if (h) lab.setAttribute("href", h);
    const ic = iconEl(doc, entry.pin === "pinned" ? "pin" : entry.icon);   // a pin: the pin glyph, whatever its kind
    if (ic) lab.appendChild(ic);
    lab.appendChild(el("span", "shell-entry-text", entry.label || (entry.pin === "pinned" && entry.id ? keptOf(entry.id) : undefined) || entry.untitled || entry.label));
    item.appendChild(lab);
    if (opts.active != null && entryKey(entry) === opts.active) item.setAttribute("aria-current", "page");
    if (entry.pin === "fixed" && typeof entry.count === "number") item.appendChild(el("span", "shell-count", entry.count));   // navigation: no count, never a dash
    if (entry.pin === "pinned" && LABELS.unpin_page) {   // unpin, on hover: the frame sends the ops (mount)
      const x = item.appendChild(el("button", "shell-unpin"));
      x.type = "button"; x.setAttribute("aria-label", LABELS.unpin_page + ": " + (entry.label || entry.untitled || "")); x.setAttribute("title", LABELS.unpin_page);
      if (typeof doc.createElementNS === "function") {
        const NS = "http://www.w3.org/2000/svg", sv = x.appendChild(doc.createElementNS(NS, "svg"));
        [["viewBox", "0 0 20 20"], ["width", "12"], ["height", "12"], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "1.75"],
         ["stroke-linecap", "round"], ["aria-hidden", "true"], ["focusable", "false"]].forEach(function (a) { sv.setAttribute(a[0], a[1]) });
        sv.appendChild(doc.createElementNS(NS, "path")).setAttribute("d", "M5.5 5.5l9 9M14.5 5.5l-9 9");
      }
    }
    if (entry.pin === "fixed" && entry.list === "settings") {   // Settings: one row at the foot, its entries one press away
      if (here === SETTINGS_FOLD) item.setAttribute("aria-current", "page");
      // one row and its link, never a list under it. The fold is built here, out of sight, and Settings' page shows it as one closed group
      // (mount, placeFold)
      item.className += " shell-settings-row";
      const fold = el("ul", "shell-fold shell-settings-fold");
      fold.setAttribute("id", "shell-settings-fold");
      // in an order a person can scan: their pages A to Z, then the agent and admin pages (an Entry's admin = True) under a small heading
      // of their own, A to Z
      const abc = function (a, b) { return String(a.label || "").localeCompare(String(b.label || "")) };
      const sm = (folded[SETTINGS_FOLD] || []).slice(), own = sm.filter(function (e) { return !e.admin }).sort(abc), adm = sm.filter(function (e) { return e.admin }).sort(abc);
      foldList(null, own, fold);
      if (adm.length) { if (own.length && LABELS.more_admin) fold.appendChild(el("li", "shell-fold-head", LABELS.more_admin)); foldList(null, adm, fold) }
      item.appendChild(fold);
      fold.hidden = true;
      settingsAt = { open: true, fold: fold, item: item };
    }
    if (entry.more === true) {
      if (!more) {
        const box = list.appendChild(el("li", "shell-more-menu")).appendChild(el("details")), sum = box.appendChild(el("summary", "shell-entry"));
        const mi = iconEl(doc, "more"); if (mi) sum.appendChild(mi);
        sum.appendChild(el("span", "shell-entry-text", LABELS.more));
        more = { box: box, list: box.appendChild(el("ul")) };
      }
      if (opts.active != null && entryKey(entry) === opts.active) more.box.setAttribute("open", "");
      if (entry.admin && !more.admin && LABELS.more_admin && adminLast) more.admin = more.list.appendChild(el("li", "shell-more-group", LABELS.more_admin));
      more.list.appendChild(item);
    } else list.appendChild(item);
  });
  // Hidden and Edit sidebar end Settings' fold; the old More box only when there is no Settings. Settings' fold is open on Settings and on
  // any page folded under it, so both are one press away, a phone's too
  const footList = function () {
    if (settingsAt) {
      if (!settingsAt.open) return null;
      return settingsAt.fold || (settingsAt.fold = settingsAt.item.appendChild(el("ul", "shell-fold")));
    }
    if (!more) {
      const box = list.appendChild(el("li", "shell-more-menu")).appendChild(el("details")), sum = box.appendChild(el("summary", "shell-entry"));
      const mi = iconEl(doc, "more"); if (mi) sum.appendChild(mi);
      sum.appendChild(el("span", "shell-entry-text", LABELS.more));
      more = { box: box, list: box.appendChild(el("ul")) };
    }
    return more.list;
  };
  const footCls = settingsAt ? "shell-fold-item " : "";
  // hidden entries one press away: Hidden (n), each with Show
  const off = (model.unpinned || []).filter(function (e) { return e && e.pin === "shown" });
  const hiddenAt = off.length && LABELS.hidden_entries && !top ? footList() : null;   // a workspace's top is the group's: nothing of it to hide or arrange
  if (hiddenAt) {
    const hb = hiddenAt.appendChild(el("li", footCls + "shell-hidden-menu")).appendChild(el("details")), hs = hb.appendChild(el("summary", "shell-entry shell-hidden-sum"));
    hs.appendChild(el("span", "shell-entry-text", LABELS.hidden_entries));
    hs.appendChild(el("span", "shell-count", off.length));
    const hl = hb.appendChild(el("ul"));
    off.forEach(function (entry) {
      const li = hl.appendChild(el("li", "shell-entry shell-hidden"));
      li.setAttribute("data-show", entryKey(entry));
      const h = opts.href ? opts.href(entry) : null, lab = li.appendChild(el(h ? "a" : "span", "shell-entry-label"));
      if (h) lab.setAttribute("href", h);
      const ic = iconEl(doc, entry.icon); if (ic) lab.appendChild(ic);
      lab.appendChild(el("span", "shell-entry-text", entry.label || (entry.pin === "pinned" && entry.id ? keptOf(entry.id) : undefined) || entry.untitled || entry.label));
      if (LABELS.show_entry) {
        const b = li.appendChild(el("button", "shell-entry-show", LABELS.show_entry));
        b.type = "button"; b.setAttribute("aria-label", LABELS.show_entry + ": " + entry.label);
      }
    });
  }
  // Edit sidebar, last
  const editAt = opts.editable && LABELS.edit_sidebar && !top ? footList() : null;
  if (editAt) {
    const eb = editAt.appendChild(el("li", footCls + "shell-edit-open")).appendChild(el("button", "shell-entry shell-edit-open-btn", LABELS.edit_sidebar));
    eb.type = "button"; eb.setAttribute("aria-haspopup", "dialog");
  }
  nav.appendChild(list);
  return nav;
}

// the “me” row's name: the signed-in viewer's record's name, else its email; null when neither is known (never “—”)
function meName(viewer) {
  if (!viewer) return null;
  for (const k of ["name", "email"]) { const v = viewer[k]; if (typeof v === "string" && v.trim()) return v.trim() }
  return null;
}

// an icon of the Shell's set, drawn from its path data with createElementNS (never markup); none when the set is not loaded
function iconEl(doc, name) {
  const set = (typeof module !== "undefined" ? require("./words.js") : { shellIcons: shellIcons }).shellIcons();
  const paths = set[name] || set["default"];
  if (!paths || typeof doc.createElementNS !== "function") return null;
  const NS = "http://www.w3.org/2000/svg", svg = doc.createElementNS(NS, "svg");
  [["class", "shell-icon"], ["viewBox", "0 0 20 20"], ["width", "20"], ["height", "20"], ["fill", "none"], ["stroke", "currentColor"],
   ["stroke-width", "1.5"], ["stroke-linecap", "round"], ["stroke-linejoin", "round"], ["aria-hidden", "true"], ["focusable", "false"]]
    .forEach(function (a) { svg.setAttribute(a[0], a[1]) });
  paths.forEach(function (d) { svg.appendChild(doc.createElementNS(NS, "path")).setAttribute("d", d) });
  return svg;
}

// ── The app frame: shellFrame.mount ───────────────────────────────────────────────────────────────────────────────────────
// mount(doc, root, {brain, contract, model, viewer, active, href}) draws the frame Shell owns into root: the sidebar, a top
// bar (the burger, the breadcrumb) and the content area; it returns {show(page, subject, crumb), stop()}.
// See ui/README.md for the contract. Words come from the compiled words (opts.words) or the data, but for the rules card's few and its dates; styled only by shell.css.
function mount(doc, root, opts) {
  (typeof module !== "undefined" ? require("./words.js") : { setWords: setWords }).setWords(opts.words, opts.icons);
  const { LABELS, MISSING } = shellLabels();
  const compose = typeof module !== "undefined" ? require("./compose.js") : shellCompose;
  const brain = opts.brain;
  if (typeof compose.useBrain === "function") compose.useBrain(brain);   // every ref press in the frame files its job through this brain
  const el = function (tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = typeof text === "string" || typeof text === "number" ? String(text) : MISSING;
    return e;
  };
  // a labelled row of steps with nothing to copy (an app's own menus), drawn as the copy rows beside it
  const howRow = function (box, label, text) {
    const r = box.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text"));
    tx.appendChild(el("span", "shell-setting-label", label)); tx.appendChild(el("div", "shell-setting-sub", text));
    return r;
  };
  let foldSlot = null;   // Settings' page's group that holds the sidebar's fold
  const app = el("div", "shell-app");
  const scrim = app.appendChild(el("div", "shell-scrim"));
  const side = app.appendChild(el("div", "shell-side-slot"));
  const top = app.appendChild(el("header", "shell-app-top"));
  // a line icon (20x20, the sidebar icons' stroke), drawn as DOM: no markup from text
  const glyph = function (paths, box) {
    const NS = "http://www.w3.org/2000/svg", s = doc.createElementNS(NS, "svg");
    [["viewBox", "0 0 " + (box || 20) + " " + (box || 20)], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", box === 24 ? "2" : "1.5"], ["stroke-linecap", "round"],
     ["stroke-linejoin", "round"], ["aria-hidden", "true"], ["focusable", "false"]].forEach(function (a) { s.setAttribute(a[0], a[1]) });
    paths.forEach(function (d) { const p = doc.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p) });
    return s;
  };
  // the sidebar button, always there: on a phone it opens the sidebar; on a desktop a press folds the sidebar away or keeps it open, and
  // while folded, hovering it shows the sidebar over the page until the pointer leaves
  const menu = app.appendChild(el("button", "shell-icon-btn shell-menu"));   // pinned at the window's top left: it never moves
  menu.type = "button"; menu.setAttribute("aria-expanded", "false"); menu.setAttribute("aria-label", LABELS.menu); menu.setAttribute("title", LABELS.menu);
  menu.appendChild(glyph(["M5 3.5h10a1.5 1.5 0 0 1 1.5 1.5v10a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 15V5A1.5 1.5 0 0 1 5 3.5z", "M8 3.5v13"]));
  const crumbs = top.appendChild(el("ol", "shell-crumbs"));
  crumbs.setAttribute("aria-label", LABELS.path);
  top.appendChild(el("span", "shell-bar-gap"));   // the page bar: the path, a spacer, copy ref, Update, Pin, Share
  const refSlot = top.appendChild(el("span", "shell-ref-slot"));
  // a phone's top bar: the last crumb as the page's title, centred, the crumbs hidden (shell.css); and a search press on the right that
  // opens the sidebar on its search box
  const titleEl = top.appendChild(el("span", "shell-top-title"));
  const findB = el("button", "shell-icon-btn shell-top-find");
  findB.type = "button"; findB.setAttribute("aria-label", LABELS.search); findB.setAttribute("title", LABELS.search);
  findB.appendChild(glyph(FIND_GLYPH));
  // the tablet's rail (shell.css, 701 to 1180 px) has no brand row: there the press shows the box beside the rail, and hides it again
  const rail = function () { const w = doc.defaultView; return !!(w && w.matchMedia && w.matchMedia("(min-width: 701px) and (max-width: 1180px)").matches) };
  findB.addEventListener("click", function () { if (rail()) { if (app.classList.contains("shell-app-find")) setFind(false); else openFind(); return } setOpen(true); openFind() });
  // a record page's own press: pin it to the viewer's sidebar, or unpin it; a list page's too (listPinOf): {id} a record already made,
  // {route, name} a list page, pinned once the host's pinList answers its record
  const graphButton = function (parent) {
    const b = parent.appendChild(el("button", "shell-pin-btn shell-graph-preview"));
    b.type = "button"; b.setAttribute("aria-label", LABELS.graph); b.setAttribute("aria-haspopup", "dialog");
    b.appendChild(glyph(["M8 11l7-5M8 13l7 5","M8 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 19a3 3 0 1 1-6 0 3 3 0 1 1 6 0"],24));
    b.appendChild(el("span", "shell-pin-now", LABELS.graph));
    return b;
  };
  // A personal layout changes only the presentation. URLs may suggest a new view.
  // Updating an existing one requires an author-matched panel request at its exact revision.
  let pendingLayout = null;
  async function restoreLayout(slot, page, words, still) {
    const win = doc.defaultView;
    if (!win || !brain.tableLayouts || !words.layout_kind) return;
    const grid = slot.querySelector("table.shell-grid-peek,.hub-home"), table = grid && brain.tableLayouts.get(grid);
    if (!table) return;
    const start = new URL(win.location.href), id = start.searchParams.get("sv");
    let row = null, base = { hidden: [], density: "default" }, notice = null;
    async function layoutCaller() {
      const [session,current] = await Promise.all([brain.whoami(),brain.freshWhoami()]);
      const key = current && callerOf(current);
      return key && session && key === callerOf(session) ? key : null;
    }
    async function resolveView(key) {
      if (!key) return {row:null,base:{hidden:[],density:"default"}};
      if (!RECORD_ID.test(key)) return;
      const [me, record] = await Promise.all([layoutCaller(), brain.byId(key,true)]);
      const layout = record && bodyOf(record.body);
      if (me && record && !record.ended && record.by === me && record.id === key &&
          layout && layout.kind === words.layout_kind && layout.page === page &&
          ["default", "compact"].includes(layout.density)) {
        return {row:record,base:{name:layout.name,hidden:Array.isArray(layout.hidden) ? layout.hidden : [],density:layout.density}};
      }
    }
    if (id) {
      const loaded = await resolveView(id).catch(() => null);
      if (!still()) return;
      if (loaded) {
        ({row,base} = loaded);
        table.register?.(row.id,bodyOf(row.body).name,base);
        table.apply(base,row.id);
      }
    }
    const version = () => row ? row.id + "@" + row.rev : "default";
    const keys = new Map(table.columns.map(c => [c.key, c.label]));
    const context = () => ({ page, base: version(),
      columns: table.columns.map(({key, label}) => ({key, label: brandText(label || key, brandName())})),
      hidden: base.hidden.filter(key => keys.has(key)), density: base.density });
    function clearNotice() {
      if (notice) notice.remove();
      notice = null;
    }
    function banner(heading, detail) {
      clearNotice();
      const bar = el("div", "shell-layout-notice");
      bar.setAttribute("role", "region"); bar.setAttribute("aria-label", heading);
      const copy = bar.appendChild(el("div", "shell-layout-message"));
      copy.setAttribute("role", "status");
      copy.appendChild(el("strong", null, heading));
      if (detail !== undefined) copy.appendChild(el("span", null, detail));
      const actions = bar.appendChild(el("div", "shell-layout-actions"));
      slot.insertBefore(bar, slot.firstChild);
      notice = bar;
      return actions;
    }
    function button(parent, label, action, primary) {
      const b = parent.appendChild(el("button", primary ? "shell-layout-confirm" : null, label));
      b.type = "button"; b.addEventListener("click", action);
      return b;
    }
    function stop() {
      pendingLayout = null;
      clearNotice();
      table.apply(base,row?.id || "");
    }
    function warn(message) {
      stop();
      button(banner(message), LABELS.close, clearNotice);
    }
    let switching = false, proposalSeq = 0;
    function dismiss() {
      ++proposalSeq;
      stop();
      table.focus?.();
    }
    async function select(key) {
      if (!still() || switching || pendingLayout?.busy) return false;
      ++proposalSeq;
      switching = true;
      table.lock?.(true);
      try {
        const loaded = await resolveView(key).catch(() => null);
        if (!still()) return false;
        if (!loaded) { warn(words.layout_changed); return false }
        ({row,base} = loaded);
        const url = new URL(win.location.href);
        url.hash = "";
        if (row) url.searchParams.set("sv",row.id);
        else url.searchParams.delete("sv");
        win.history.replaceState(win.history.state, "", url);
        stop();
        if (brain.tableChanged) brain.tableChanged();
        return true;
      } finally { switching = false; table.lock?.(false) }
    }
    // Both an edit and its inverse use the same author, exact revision and retry path.
    function bindSave(actions, draft, label, data, updating, undoing = false) {
      const expected = version(), before = base;
      const args = Object.assign({ request_id: draft.request }, data,
        updating ? { layout: row.id, rev: row.rev } : { page });
      const detail = notice.querySelector(".shell-layout-message span");
      button(actions, label, async () => {
        if (draft.busy || switching || !still() || !actions.isConnected || version() !== expected) return;
        if (pendingLayout && pendingLayout !== draft) return;
        ++proposalSeq;
        pendingLayout = draft;
        draft.busy = true;
        const lock = value => {
          table.lock?.(value);
          for (const control of actions.children) control.disabled = value;
        };
        lock(true);
        detail.textContent = words.layout_saving;
        try {
          const current = await layoutCaller();
          if (!still() || pendingLayout !== draft) return;
          if (!current || current !== draft.author || version() !== expected) return warn(words.layout_changed);
          const result = await brain.tool(updating ? words.layout_edit : words.layout_create, args);
          const saved = result?.structuredContent?.results?.[0];
          if (!RECORD_ID.test(saved?.id) || !Number.isInteger(saved.rev) ||
              updating && (saved.id !== row.id || saved.rev !== row.rev + 1)) throw new Error();
          brain.forget?.(saved.id);
          if (!still() || pendingLayout !== draft) return;
          pendingLayout = null;
          const url = new URL(win.location.href);
          url.searchParams.set("sv", saved.id);
          win.history.replaceState(win.history.state, "", url);
          base = data;
          row = saved;
          table.register?.(saved.id,data.name,data);
          table.apply(data,saved.id);
          const done = banner((undoing ? words.layout_restored : words.layout_saved) + " · " + data.name, "");
          if (updating && !undoing && before.name) {
            bindSave(done, {author:current, request:win.crypto.randomUUID()}, LABELS.undo_last, before, true, true);
          }
          url.searchParams.delete("sv");
          if (table.register) button(done, words.layout_reset, () => select(""));
          else done.appendChild(el("a", null, words.layout_reset)).setAttribute("href", url.pathname + url.search);
          button(done, LABELS.close, () => {clearNotice(); table.focus?.()});
          done.firstElementChild.focus({preventScroll:true});
          brain.tableChanged?.();
        } catch (e) {
          if (!still() || pendingLayout !== draft) return;
          if (e.stale) return warn(words.layout_changed);
          if (undoing) pendingLayout = null;
          detail.textContent = words.layout_failed;
        } finally { draft.busy = false; lock(false) }
      }, !undoing);
    }
    function show(draft) {
      if (!still() || switching || draft.page !== page || pendingLayout && pendingLayout.busy) return;
      if (draft.base !== version()) return warn(words.layout_changed);
      const name = typeof draft.name === "string" && draft.name.trim();
      const hidden = draft.hidden, density = draft.density;
      if (!name || name.length > 100 || !Array.isArray(hidden) || hidden.length > keys.size ||
          new Set(hidden).size !== hidden.length || !hidden.every(k => keys.has(k)) ||
          !["compact", "default"].includes(density)) return warn(words.layout_invalid);
      // Keep options belonging to a different tab when saving an update from this one.
      const data = { name, density, hidden: hidden.concat(base.hidden.filter(k => !keys.has(k))) };
      const updating = !!row && !draft.asNew;
      const description = [];
      if (density !== base.density) description.push(density === "compact" ? words.layout_compact : words.layout_default);
      function changes(label, from, to) {
        const names = to.filter(k => keys.has(k) && !from.includes(k)).map(k => keys.get(k));
        if (names.length) description.push(label + " " + names.join(", "));
      }
      changes(words.layout_hidden,base.hidden,hidden);
      changes(words.layout_visible,hidden,base.hidden);
      const actions = banner(words.layout_preview + " · " + name, description.join(" · "));
      pendingLayout = draft;
      table.apply(data);
      const cancel = button(actions, LABELS.cancel, dismiss);
      bindSave(actions, draft, updating ? words.layout_update : words.layout_new, data, updating);
      notice.addEventListener("keydown", e => {
        if (e.key === "Escape" && !draft.busy) { e.preventDefault(); dismiss() }
      });
      function reveal() {
        if (!still() || pendingLayout !== draft || !notice?.isConnected) return;
        notice.scrollIntoView({block:"nearest"});
        cancel.focus({ preventScroll: true });
      }
      if (!draft.restoring) reveal();
    }
    const preview = async (proposal, author) => {
      if (!author || doc.hidden || !still() || switching || pendingLayout?.busy || proposal.page !== page) return;
      const seq = ++proposalSeq;
      const current = await layoutCaller().catch(()=>null);
      if (seq === proposalSeq && current === author && !doc.hidden && still())
        show({ ...proposal, author, request: win.crypto.randomUUID(), busy: false, restoring: false });
    };
    brain.openTable = { context, preview, select };
    table.ready?.();
    if (id && !row) warn(words.layout_changed);
    if (row && brain.tableChanged) brain.tableChanged();
    if (pendingLayout && pendingLayout.page === page && !pendingLayout.busy) {
      const draft = pendingLayout;
      const caller = await layoutCaller().catch(()=>null);
      if (!still() || draft !== pendingLayout || switching || proposalSeq) return;
      if (caller && draft.author === caller) show({ ...draft, restoring: true });
      else warn(words.layout_changed);
    } else if (!id && start.hash.startsWith("#preview=") && start.hash.length <= 4096) {
      const params = new URLSearchParams(start.hash.slice(1));
      start.hash = "";
      win.history.replaceState(win.history.state, "", start);
      const caller = await layoutCaller().catch(()=>null);
      if (!still() || switching || proposalSeq) return;
      if (!caller) return warn(words.layout_changed);
      show({ page, base: "default", author:caller, name: params.get("name"), hidden: params.getAll("hide"),
        density: params.get("preview"), request: win.crypto.randomUUID() });
    }
  }
  const graphB = brain && brain.graphContext ? graphButton(top) : null;
  let pageGraph = null;
  const pinB = top.appendChild(el("button", "shell-pin-btn"));
  pinB.type = "button"; pinB.hidden = true;
  let pinFor = null, pinning = false;
  function pinnedEntry(p) {   // the pinned entry this page is: its record, or a pinned record that opens as this list
    return (model && model.entries || []).filter(function (e) { return e.pin === "pinned" && (p.id ? String(e.id) === String(p.id) : sameRoute(e.opens, p.route)) })[0] || null;
  }
  function drawPin() {
    pinB.hidden = !pinFor || !model || !opts.write || (!pinFor.id && typeof opts.pinList !== "function");
    if (pinB.hidden) return;
    const on = !!pinnedEntry(pinFor);
    // a pushpin, then Pin; once pinned, Pinned with aria-pressed (a press unpins). A plain button, no tint
    pinB.textContent = "";
    pinB.appendChild(glyph(PIN_GLYPH, 24));
    pinB.appendChild(el("span", "shell-pin-now", on ? (LABELS.pinned_page || LABELS.unpin_page) : LABELS.pin_page));
    pinB.title = on ? LABELS.unpin_page : LABELS.pin_page;
    pinB.setAttribute("aria-label",pinB.title);
    pinB.setAttribute("aria-pressed", on ? "true" : "false");
    pinB.disabled = pinning;
  }
  pinB.addEventListener("click", function () {
    const p = pinFor; if (!p || !model || pinning || !opts.write) return;
    const ent = pinnedEntry(p), pins = model.pins;
    pinning = true; drawPin();
    const done = function () { pinning = false; drawPin() };
    const w = ent ? opts.write(unpinOps(model.pins, ent, model)) : p.id ? opts.write(pinOps(model.pins, p.id, model))
      : Promise.resolve(opts.pinList(p.route, p.name)).then(function (id) {   // the list's record, made once a route by its package
        return typeof id === "string" && /^[0-9a-f-]{36}$/i.test(id) ? opts.write(pinOps(pins, id.toLowerCase(), model)) : null;
      });
    Promise.resolve(w).then(function () { return opts.pinned ? opts.pinned() : null }).then(done, done);   // the sidebar read again: the page in it, or gone
  });
  // the ref presses (compose.refPress, one for every page): a record's page has copy ref (view), Update and, after Pin, Share (space);
  // a list, its view ref. Update turns warn when the record says sources are overdue (stale, stale_detail: read, never derived)
  const spaceSlot = top.appendChild(el("span", "shell-ref-slot"));
  function press(word, id, intent, paths, cls, say) {   // a glyph, then its word; no word: an icon button named by its tip
    const b = compose.refPress(doc, "", id, intent, "shell-bar-btn" + (cls ? " " + cls : ""), say);
    if (paths) { const g = b.appendChild(glyph(paths, 24)); g.setAttribute("width", "14"); g.setAttribute("height", "14") }   // 14 px inline with its word, whatever the CSS
    if (word) b.appendChild(el("span", "shell-bar-word", word));
    return b;
  }
  function overdue(c) {
    const n = c && typeof c.stale === "number" && c.stale > 0 ? c.stale : c && Array.isArray(c.stale_detail) ? c.stale_detail.length : 0;
    return n > 0 ? Math.floor(n) : 0;
  }
  let updateDialog = null;
  async function webAccess(words, expected, capability = words.update_cloud) {
    const who = await brain.freshWhoami();
    if (!callerOf(who) || (expected && callerOf(who) !== expected) || !Array.isArray(who[words.update_capability]) || !who[words.update_capability].includes(capability)) throw Error();
    const owner = callerOf(who);
    const data = await brain.find({kind:words.hub_profiles,fresh:true,order:"at",desc:true,lim:40,withAuthor:true});
    const profile = compose.personalModel(data.results.filter(r=>r.by===owner),["research","default",words.hub_fallback_role]);
    if (data.cursor || data.left_out || !profile || !/^[0-9a-f-]{36}$/.test(profile.body.connection)) throw Error();
    let details;
    const scope = await compose.connectionScope(doc.defaultView,profile.body.connection,"web", value=>{ details=value });
    return {profile, scope, owner, details};
  }

  const pendingShortcuts = new Map(), uncertainShortcuts = new Map();
  function recordShortcuts(subject, items, title, sub) {
    if (!RECORD_ID.test(subject) || typeof shellShortcuts === "undefined") return null;
    const words = shellLabels().SENTENCES || {};
    const renderedOwner = brain.whoami().then(callerOf).catch(()=>null);
    const context = [title, sub].filter(x => typeof x === "string" && x.trim()).join(" · ").slice(0, 340);
    const task = {async:true, run:()=>handoff(false)};
    const command = key => ({async:true, hint:words.shortcut_cost+" "+context, run:()=>submit(key)});
    const view = shellShortcuts.render({doc, el, glyph, words, items, commands:{
      web: {async:true, hint:words.shortcut_authorize+" · "+context, scope:words.shortcut_scope_label, run:()=>handoff(true)}, industry: command("industry"),
      link: task,
      configure: {run:()=>copy(words.shortcut_customize, words.shortcut_paste)}
    }});
    if (!view) return null;
    const {host, status, busy} = view;
    let timer, generation = 0, slot, retry, submitting = false, tracking = false;
    async function handoff(cloud) {
      if (submitting || tracking) return;
      submitting = true;
      ++generation;
      doc.defaultView.clearTimeout(timer);
      busy(true);
      status.textContent = words.shortcut_job_pending;
      try {
        const owner = await renderedOwner;
        if (!owner || !host.isConnected || callerOf(await brain.freshWhoami()) !== owner) throw Error();
        const result = await brain.tool(words.shortcut_job_tool, {about:subject});
        const id = toolResultId(result);
        if (!id || id === subject || result.isError) throw Error();
        const job = await brain.byId(id, true);
        const data = bodyOf(job?.body);
        if (!data || job.id !== id || job.by !== owner || job.ended || data.stage === "closed" ||
            data.kind !== words.update_record || data.about !== subject ||
            callerOf(await brain.freshWhoami()) !== owner) throw Error();
        if (!host.isConnected) return;
        const href = doc.defaultView.location.origin+"/?o="+id;
        const prompt = words.shortcut_job_prompt.replace("{id}",id).replace("{url}",href);
        if (cloud) {
          await dispatch(owner, job, data, prompt);
          return;
        }
        const copied = await compose.copyText(doc,prompt);
        if (!copied) compose.copyByHand(doc,prompt);
        status.textContent = copied ? words.shortcut_prompt_copied+" · " : "";
        const link = status.appendChild(el("a",null,words.shortcut_job_open));
        link.href = href;
      } catch (_) {
        status.textContent = cloud ? words.shortcut_failed : words.shortcut_job_error;
      } finally {
        submitting = false;
        busy(tracking);
      }
    }

    async function dispatch(owner, job, data, prompt) {
      const current = async () => {
        const who = await brain.freshWhoami();
        if (!host.isConnected || callerOf(who)!==owner ||
            !who[words.update_capability]?.includes(words.shortcut_dispatch)) throw Error();
      };
      await current();
      const id = job.id;
      const watch = () => {
        slot = owner+"/"+subject;
        pendingShortcuts.set(slot,id);
        tracking = true;
        status.textContent = words.update_cloud_wait;
        read();
      };
      if (data.stage==="claimed") return watch();
      const {profile,scope,details} = await webAccess(words,owner,words.shortcut_dispatch);
      if (scope!=="enabled" || !details?.purposes.includes("chat_tools") ||
          !Number.isSafeInteger(details.consent_revision)) {
        status.textContent = words.shortcut_access+" ";
        status.appendChild(el("a",null,words.update_settings)).href = "/panel/connect/"+profile.body.connection;
        return;
      }
      let rev = job.rev;
      if (!Number.isSafeInteger(rev)) throw Error();
      if (["done","failed"].includes(data.stage)) {
        await current();
        await brain.tool(words.shortcut_again,{record:id,rev,from:data.stage,next:words.shortcut_job_pending});
        rev++;
      } else if (data.stage!=="waiting") throw Error();
      const request = words.shortcut_update_key+rev;
      if (data.request === words.shortcut_update_key+(rev-1)) return watch();
      const dispatch = JSON.stringify({scope:"caller-mcp-v2",prompt,creator:words.shortcut_job_tool,about:subject,public_name:title,connection:profile.body.connection,
        model:profile.body.model,consent_revision:details.consent_revision});
      await current();
      try {
        await brain.tool(words.shortcut_dispatch,{job:id,rev,request,dispatch},true);
      } catch (error) {
        const latest = await brain.byId(id,true);
        if (latest?.by!==owner || bodyOf(latest.body)?.request!==request) throw error;
      }
      watch();
    }
    async function copy(text, message) {
      if (!await compose.copyText(doc,text)) return compose.copyByHand(doc,text);
      if (host.querySelector("[aria-busy=true]")) return;
      status.textContent = message;
      doc.defaultView.setTimeout(()=>{ if (status.textContent === message) status.textContent = "" }, 3500);
    }
    async function ownJobs(owner) {
      const data = await brain.find({kind:words.update_record, fresh:true, withAuthor:true, order:"at", desc:true, lim:50,
        where:{all:[{path:"record.about",op:"eq",value:subject},{path:"record.role",op:"eq",value:words.update_role}]}});
      return data.results.filter(x=>x.by===owner && x.body?.about===subject && x.body.role===words.update_role);
    }
    const running = x => ["waiting","claimed"].includes(x.body.stage);
    function showJob(job) {
      const b = job.body;
      const watched = tracking || pendingShortcuts.get(slot) === job.id;
      const enrichment = b.request?.startsWith(words.shortcut_update_key);
      tracking = running(job);
      busy(tracking);
      const empty = words.shortcut_empty_prefix && b.next?.startsWith(words.shortcut_empty_prefix);
      const result = b.stage==="done" ? words.shortcut_checked :
        empty ? words.shortcut_empty : words.shortcut_failed || words.update_cloud_failed;
      status.textContent = b.stage==="waiting" ? words.update_cloud_wait :
        b.stage==="claimed" ? (enrichment && b.said || words.update_cloud_busy) :
        enrichment && b.next || result;
      if (tracking) pendingShortcuts.set(slot,job.id);
      else {
        pendingShortcuts.delete(slot);
        if (enrichment && watched) host.dispatchEvent(new doc.defaultView.CustomEvent("shell-recheck",
          {bubbles:true, detail:{id:subject}}));
      }
    }
    async function read() {
      const current = ++generation;
      const active = () => current === generation && host.isConnected;
      const later = () => { timer = doc.defaultView.setTimeout(()=>{ if (active()) read() }, 3000) };
      try {
        const owner = await renderedOwner;
        if (!owner || !active()) return;
        slot = owner+"/"+subject;
        retry = uncertainShortcuts.get(slot);
        if (!tracking && !retry && !pendingShortcuts.has(slot)) return;
        const who = await brain.freshWhoami();
        if (!active()) return;
        if (callerOf(who)!==owner) { busy(true); status.textContent=words.shortcut_unavailable; return }
        if (!Array.isArray(who[words.update_capability]) || ![words.shortcut_dispatch,words.update_cloud].some(k=>who[words.update_capability].includes(k))) return;
        const pending = pendingShortcuts.get(slot);
        const row = pending && await brain.byId(pending,true);
        if (!active()) return;
        if (row && row.by===owner && bodyOf(row.body)?.about===subject) {
          showJob({...row,body:bodyOf(row.body)});
          if (tracking) later();
          return;
        }
        const jobs = await ownJobs(owner);
        if (!active()) return;
        const job = jobs.find(running) || (pending ? jobs.find(x=>x.id===pending) :
          retry ? jobs.find(x=>x.body.request===retry.request) : jobs[0]);
        if (!job) {
          if (pending) { busy(true); status.textContent=words.shortcut_verify; later() }
          else if (retry) { busy(false); status.textContent=words.shortcut_unknown; later() }
          return;
        }
        if (retry && job.body.request===retry.request) {
          uncertainShortcuts.delete(slot);
          retry = null;
        }
        showJob(job);
        if (tracking) later();
      } catch (_) {
        if (active() && (tracking || retry || pendingShortcuts.has(slot))) {
          if (retry && !tracking) busy(false);
          status.textContent = words.shortcut_retry;
          later();
        }
      }
    }
    async function submit(key) {
      if (!context || submitting || tracking || pendingShortcuts.has(slot)) return;
      submitting = true;
      ++generation;
      doc.defaultView.clearTimeout(timer);
      busy(true);
      status.textContent = words.shortcut_lookup;
      let sent = false;
      try {
        const owner = await renderedOwner;
        if (!owner || callerOf(await brain.freshWhoami())!==owner) throw Error();
        slot = owner+"/"+subject;
        retry = uncertainShortcuts.get(slot);
        const jobs = await ownJobs(owner);
        if (!host.isConnected) return;
        const existing = jobs.find(running) || (retry && jobs.find(x=>x.body.request===retry.request));
        if (existing) { showJob(existing); read(); return }
        status.textContent = words.shortcut_check;
        const {profile,scope} = await webAccess(words,owner);
        if (!host.isConnected) return;
        if (scope !== "enabled") {
          status.textContent = words.shortcut_scope+" ";
          const a = status.appendChild(el("a",null,words.update_settings));
          a.href = "/panel/connect/"+profile.body.connection;
          return;
        }
        const prompt = context+"\n\n"+words.shortcut_industry_prompt;
        // The server keys creates by caller, subject and request. Concurrent
        // tabs observing the same last run submit the same successor key.
        const request = "shortcut-"+(jobs[0]?.id || "first");
        if (retry && retry.request.startsWith(words.shortcut_update_key)) {
          status.textContent = words.shortcut_unknown;
          read();
          return;
        }
        const payload = retry || Object.freeze({about:subject, prompt, request});
        const current = await brain.freshWhoami();
        if (!host.isConnected || callerOf(current)!==owner ||
            !current[words.update_capability]?.includes(words.update_cloud)) throw Error();
        retry = payload;
        uncertainShortcuts.set(slot,payload);
        status.textContent = words.shortcut_sending;
        sent = true;
        const result = await brain.tool(words.update_cloud, retry, true);
        const id = toolResultId(result);
        if (!id) throw Error();
        uncertainShortcuts.delete(slot);
        retry = null;
        pendingShortcuts.set(slot,id);
        status.textContent = words.update_cloud_wait;
        read();
      } catch (error) {
        if (sent) {
          status.textContent = words.shortcut_verify;
          read();
        } else status.textContent = words.shortcut_unavailable;
      } finally {
        submitting = false;
        if (!tracking && !sent && !pendingShortcuts.has(slot)) busy(false);
      }
    }
    doc.defaultView.setTimeout(()=>{ if (host.isConnected && !submitting) read() },0);
    return host;
  }

  function editUpdate(subject, crumb, trigger, words, cloud, name) {
    if (updateDialog) return;
    const d = app.appendChild(el("dialog", "shell-update-dialog"));
    updateDialog = d;
    const title = d.appendChild(el("h2", null, words.update_heading));
    title.id = "shell-update-heading"; d.setAttribute("aria-labelledby", title.id);
    const label = d.appendChild(el("label", null, words.update_instructions));
    const input = label.appendChild(el("textarea"));
    input.rows = 6; input.maxLength = 4000;
    input.value = words["update_kind_" + String(crumb && crumb.kind).toLowerCase()] || (cloud ? words.update_cloud_default : words.update_default);
    if (cloud && name) input.value = String(name).trim().slice(0, 300) + "\n\n" + input.value;
    const note = d.appendChild(el("p", null, cloud ? words.update_cloud_hint : words.update_hint));
    note.setAttribute("role", "status");
    const row = d.appendChild(el("div", "shell-update-actions"));
    const cancel = row.appendChild(el("button", null, LABELS.cancel));
    const submit = row.appendChild(el("button", "shell-update-send", cloud ? words.update_cloud_send : words.update_send));
    cancel.type = submit.type = "button";
    const paid = cloud;
    const owner = paid && callerOf(paid);
    const ordinary = paid && row.insertBefore(el("button",null,words.update_send),submit);
    const settings = paid && d.insertBefore(el("a",null,words.update_settings),row);
    let version = 0, selected = "", opened = false;
    async function checkWeb() {
      const current = ++version;
      try {
        const {profile, scope} = await webAccess(words, owner);
        if (current !== version || !d.open || job) return false;
        const key = JSON.stringify([profile.id,profile.body.connection,profile.body.model]);
        const changed = selected && selected !== key;
        selected = key;
        settings.href = "/panel/connect/"+profile.body.connection;
        settings.hidden = false;
        note.textContent = scope === "disabled" ? words.update_scope_off : scope !== "enabled" ?
          words.update_scope_unknown : changed ? words.update_model_changed : words.update_cloud_hint;
        return !changed && scope === "enabled";
      } catch (_) {
        if (current === version && d.open && !job) {
          settings.hidden = true;
          note.textContent = words.update_scope_unknown;
        }
        return false;
      }
    }
    if (paid) {
      settings.hidden = true;
      settings.target = "_blank";
      settings.rel = "noopener";
      settings.onclick = () => { opened = true };
      const recheckSettings = () => {
        if (opened && !pending && d.open && !job && !doc.hidden) { opened = false; checkWeb() }
      };
      doc.defaultView.addEventListener("focus",recheckSettings);
      doc.addEventListener("visibilitychange",recheckSettings);
      d.addEventListener("close",() => {
        version++;
        doc.defaultView.removeEventListener("focus",recheckSettings);
        doc.removeEventListener("visibilitychange",recheckSettings);
      });
    }
    let pending = false, previous = "", request = "", job = "";
    function refresh() { submit.disabled = pending || !input.value.trim(); if (ordinary) ordinary.disabled = submit.disabled }
    input.addEventListener("input", refresh);
    cancel.addEventListener("click", function () { d.close() });
    d.addEventListener("close", function () {
      d.remove(); if (updateDialog === d) updateDialog = null;
      if (trigger.isConnected) trigger.focus();
      if (!cloud && job && trigger.isConnected) recheck();
    });
    function recheck() {
      app.dispatchEvent(new doc.defaultView.CustomEvent("shell-recheck", { bubbles: true, detail: { id: subject } }));
    }
    if (ordinary) ordinary.onclick = () => requestUpdate(false);
    submit.addEventListener("click", () => requestUpdate(!!paid));
    async function requestUpdate(useCloud) {
      if (pending) return;
      if (job) {
        const line = words.update_line.replace("{job}", job);
        if (await compose.copyText(doc, line)) submit.textContent = LABELS.copied;
        else { label.hidden = false; input.readOnly = true; input.value = line; input.focus(); input.select() }
        return;
      }
      const prompt = input.value.trim();
      if (!prompt) return;
      if (previous !== prompt) {
        request = doc.defaultView.crypto.randomUUID();
        previous = prompt;
      }
      pending = true; input.readOnly = true; refresh(); note.textContent = words.ref_wait;
      try {
        if (useCloud && !await checkWeb()) { pending = false; input.readOnly = false; refresh(); return }
        if (!d.open) return;
        cloud = useCloud;
        const args = { about: subject, prompt, request };
        const result = await brain.tool(cloud ? words.update_cloud : words.update_tool, args, cloud);
        if (result && !result.isError) job = toolResultId(result);
      } catch (_) {}
      pending = false; refresh();
      if (!job) { input.readOnly = false; note.textContent = words.update_error; input.focus(); return }
      if (ordinary) ordinary.hidden = settings.hidden = true;
      label.hidden = true; title.textContent = words.update_queued;
      if (cloud) {
        note.textContent = words.update_cloud_next; cancel.textContent = LABELS.close; submit.hidden = true;
        if (trigger.isConnected && shownAs && shownAs[1] === subject)
          show(shownAs[0], subject, shownAs[2], true, false);
      } else {
        note.textContent = words.update_next; cancel.textContent = LABELS.close; submit.textContent = words.update_copy;
      }
      if (!cloud && !d.open && trigger.isConnected) recheck();
    }
    d.showModal(); input.focus(); refresh();
    if (paid) checkWeb();
  }
  async function showUpdates(slot, subject, words, who, still) {
    if (!who || !(Array.isArray(who[words.update_capability]) && who[words.update_capability].includes(words.update_cloud)) || !still() || !brain.find) return;
    const me = String(callerOf(who));
    const box = el("section", "shell-web-update");
    box.setAttribute("aria-live", "polite");
    async function read() {
      if (!still()) return;
      try {
        const a = await brain.find({ kind: words.update_record, withAuthor: true, order: "at", desc: true, lim: 10,
          where: { all: [{ path: "record.about", op: "eq", value: subject }, { path: "record.role", op: "eq", value: words.update_role }] } });
        if (!still()) return;
        if (!a || !a.results) throw new Error();
        const rows = a.results.filter(x => x.by === me && x.body && x.body.about === subject && x.body.role === words.update_role);
        if (!rows.length) return;
        const row = rows[0], b = row.body, waiting = b.stage === "waiting", busy = b.stage === "claimed";
        const last = rows.find(x => x.body.stage === "done" && x.body.findings);
        box.textContent = "";
        const head = box.appendChild(el("div", "shell-web-heading"));
        head.appendChild(el("strong", null, words.update_research));
        if (opts.recordHref && RECORD_ID.test(row.id)) {
          const link = head.appendChild(el("a", null, words.update_cloud_open)); link.href = opts.recordHref(row.id);
        }
        const status = waiting ? words.update_cloud_wait : busy ? b.said || words.update_cloud_busy :
          b.stage === "done" ? words.update_cloud_done : b.next || words.update_cloud_failed;
        box.appendChild(el("small", null, status));
        if (last) {
          for (const para of String(last.body.findings).split("\n\n")) {
            const block = box.appendChild(el("p"));
            for (const line of para.split("\n")) block.appendChild(el("span", null, line));
          }
          box.appendChild(el("small", null, [String(last.at || "").slice(0, 10), last.body.summary].filter(Boolean).join(" · ")));
        }
        if (!box.parentNode && slot.parentNode) slot.parentNode.insertBefore(box, slot);
        if (waiting || busy) doc.defaultView.setTimeout(read, 5000);
      } catch (_) {
        if (still()) doc.defaultView.setTimeout(read, 10000);
      }
    }
    await read();
  }
  function drawRef(subject, crumb, name) {
    [refSlot, spaceSlot].forEach(function (s) { while (s.firstChild) s.removeChild(s.firstChild) });
    const id = subject || (crumb && crumb.ref ? compose.listRef(crumb.ref) : null) || null;   // a list: list:<name>
    refSlot.hidden = !id; spaceSlot.hidden = !subject;
    if (!subject) { if (id) refSlot.appendChild(compose.refPress(doc, LABELS.ref_view, id, "view")); return }
    const SAY = shellLabels().SENTENCES || {};
    const cp = refSlot.appendChild(press(null, subject, "view", LINK_GLYPH, "shell-bar-icon", "ref_copied_to"));   // copy ref: the plain pill, no purpose
    cp.setAttribute("aria-label", LABELS.copy_ref);
    cp.setAttribute("title", SAY.copy_ref_tip ? String(SAY.copy_ref_tip).replace("{ref}", cp.getAttribute("data-ref") || "") : LABELS.copy_ref);
    const n = overdue(crumb), warn = n ? "shell-bar-warn" : null;
    let up;
    if (SAY.update_tool && SAY.update_default && brain && typeof brain.tool === "function" && doc.defaultView && doc.defaultView.HTMLDialogElement && doc.defaultView.crypto && doc.defaultView.crypto.randomUUID) {
      up = refSlot.appendChild(el("button", "shell-bar-btn" + (warn ? " " + warn : "")));
      up.type = "button"; up.setAttribute("aria-haspopup", "dialog");
      const g = up.appendChild(glyph(REFRESH_GLYPH, 24)); g.setAttribute("width", "14"); g.setAttribute("height", "14");
      up.appendChild(el("span", "shell-bar-word", LABELS.ref_update));
      up.addEventListener("click", async function () {
        const who = SAY.update_cloud && brain.whoami ? await brain.whoami().catch(() => null) : null;
        if (up.isConnected) editUpdate(subject, crumb, up, SAY, who && Array.isArray(who[SAY.update_capability]) && who[SAY.update_capability].includes(SAY.update_cloud) ? who : null, name);
      });
    } else up = refSlot.appendChild(press(LABELS.ref_update, subject, "update", REFRESH_GLYPH, warn));
    const tip = n ? (n === 1 ? SAY.source_overdue_one : SAY.sources_overdue) : SAY.update_tip;
    const actions = content.querySelector(".shell-shortcuts");
    if (actions) up.hidden = true;
    if (tip) up.setAttribute("title", String(tip).replace("{n}", String(n)));
    const menu = actions?.querySelector(".shell-shortcut-menu");
    spaceSlot.hidden = !!menu;
    (menu || spaceSlot).appendChild(press(LABELS.share_page, subject, "space", null, menu ? "shell-shortcut" : "shell-bar-share"));
  }
  top.appendChild(findB);   // the top bar's right end
  const content = app.appendChild(el("main", "shell-app-content"));
  root.appendChild(app);

  // opts.model may be the sidebar still being read: the frame draws now, and the sidebar when its reads arrive
  const modelLater = opts.model && typeof opts.model.then === "function" ? opts.model : null;
  const session = sessionGuard(brain);   // who this page was loaded for
  let nav = null, model = modelLater ? null : opts.model || null, viewer = opts.viewer || null, active = opts.active, stopPage = null, live = true, turn = 0;
  let onModel = null;   // a page waiting on the sidebar's whole model (Onboard me's way on), told when it comes
  // a test user (testUser): a thin band at the top, “Back to me” and “Delete and start again”; else the foot's “Try as a new user”.
  // Each press is testPress over opts.testDoor (host.js testStep), then opts.go loads where it lands; without both, none is drawn.
  // A refusal is said in place; one after the tab went back to its owner is kept for the next load (TEST_SAID) and said there once
  const TSAY = function (k) { return (shellLabels().SENTENCES || {})[k] };
  let testId = null, testOwner = null, testKnown = false, testSaid = null, band = null;
  try { if (typeof sessionStorage !== "undefined" && sessionStorage) { testSaid = sessionStorage.getItem(TEST_SAID); sessionStorage.removeItem(TEST_SAID) } } catch (e) {}
  const failedLine = function (why) { return String(TSAY("test_failed") || "{why}").split("{why}").join(String(why)) };
  function testRun(what, btn, onWhy) {
    if (!opts.testDoor || !opts.go) return Promise.resolve();
    if (btn) btn.disabled = true;
    return testPress(what, opts.testDoor, testId, testOwner).then(function (r) {
      if (r.go) {
        if (r.why) try { sessionStorage.setItem(TEST_SAID, failedLine(r.why)) } catch (e) {}
        return opts.go(r.go);
      }
      if (btn) btn.disabled = false;
      onWhy(failedLine(r.why));
    });
  }
  function drawBand() {
    const on = !!(testId && opts.testDoor && opts.go && TSAY("test_user")), de = doc.documentElement;   // words older than this engine: no band
    if (de && de.classList) de.classList.toggle("shell-test-on", on);   // :root holds the band's height, so the fixed bars move down by it
    if (!on) { if (band && band.parentNode) band.parentNode.removeChild(band); band = null; return }
    if (band) return;
    band = el("div", "shell-test-band"); band.setAttribute("role", "region"); band.setAttribute("aria-label", TSAY("test_user"));
    band.appendChild(el("span", "shell-test-band-what", TSAY("test_user")));
    const note = el("span", "shell-test-band-note");
    [["back", "test_back"], ["stop", "test_stop"], ["again", "test_again"]].forEach(function (x) {
      if (!TSAY(x[1])) return;   // words older than this engine: no such press
      band.appendChild(el("span", "shell-test-band-dot", "\u00b7")).setAttribute("aria-hidden", "true");
      const b = band.appendChild(el("button", "shell-test-band-press", TSAY(x[1]))); b.type = "button";
      b.addEventListener("click", function () { note.textContent = ""; testRun(x[0], b, function (w) { note.textContent = w }) });
    });
    note.setAttribute("role", "alert"); band.appendChild(note);
    app.insertBefore(band, app.firstChild);
  }
  if (opts.testDoor && opts.go) testWho(brain).then(function (t) { testId = t && t.id; testOwner = t && t.owner; testKnown = true; if (!live) return; drawBand(); drawNav() });
  // {brand} in a package's words is drawn as the current face's or workspace's brand name, else the Shell's own (LABELS.brand). Display
  // only: text and the placeholder, title and aria-label attributes in the page; never a field's value or an editable region, so nothing
  // filled here is written back
  const BRAND_MARK = "{brand}", BRAND_ATTRS = ["placeholder", "title", "aria-label"];
  // the viewer's own name for it first (Settings), then the face's or workspace's brand; the calls the catalog's brand part names get
  // only a name someone chose (brandArg: none, and the service's own default stands), the words fall back to the Shell's own
  const brandOwn = function () { return model && typeof model.brand_own === "string" && model.brand_own ? model.brand_own : null };
  const brandFace = function () { const ws = model && model.frame, own = ws && ws.brand; return own && own.name ? String(own.name) : null };
  function brandArg() { return brandOwn() || brandFace() || null }
  const brandName = function () { return String(brandArg() || LABELS.brand || "") };
  const brandText = (value, name) => String(value).split(BRAND_MARK).join(name);
  // the calls the catalog's brand part names for save get the name too (the meetings account's default, which the service gives a bot
  // sent with no name: the calendar's own), each through the connection door as the viewer; once all answered, a brand_name_saved
  // fact says so. A refusal (no Grant yet, a call not pinned yet) leaves it unsaid, and the next load tries again
  function brandSave(name) {
    const cat = typeof shellCatalog !== "undefined" ? shellCatalog : null, saves = cat && typeof cat.brandSaves === "function" ? cat.brandSaves() : [];
    const n = String(name || "").trim().slice(0, BRAND_NAME_MAX);
    if (!n || !saves.length || !brain || typeof brain.ask !== "function" || !opts.write) return Promise.resolve(false);
    return Promise.resolve().then(function () {   // each request asks who the session is by itself (host.js send)
      return Promise.all(saves.map(function (s) { const a = {}; a[s.arg] = n; return brain.ask("connection", { connection: s.connection, call: s.call, args: a }) }));
    }).then(function () { return opts.write(brandSavedOps(model && model.pins, n)) })
      .then(function (res) {
        const made = res && res.results && res.results[0];
        if (model && typeof model.pins !== "string" && made && made.id) model.pins = String(made.id);
        if (model) model.brand_saved = n; return true;
      }, function () { return false });
  }
  const editableAt = function (n) { const e = n && (n.nodeType === 1 ? n : n.parentElement); return !!(e && e.closest && e.closest("input, textarea, [contenteditable]:not([contenteditable='false'])")) };
  function brandFill(root) {
    const name = brandName(); if (!name || !root) return;
    const text = function (t) { const v = t.nodeValue; if (v && v.indexOf(BRAND_MARK) >= 0 && !editableAt(t)) t.nodeValue = brandText(v, name) };
    const attrs = function (e) { BRAND_ATTRS.forEach(function (a) { const v = e.getAttribute(a); if (v && v.indexOf(BRAND_MARK) >= 0) e.setAttribute(a, brandText(v, name)) }) };
    if (root.nodeType === 3) { text(root); return }
    if (root.nodeType !== 1 || typeof doc.createTreeWalker !== "function") return;
    attrs(root);
    const w = doc.createTreeWalker(root, 5);   // elements and text
    for (let n = w.nextNode(); n; n = w.nextNode()) { if (n.nodeType === 3) text(n); else attrs(n) }
  }
  { const MO = doc.defaultView && doc.defaultView.MutationObserver, root = doc.body || app;
    if (typeof MO === "function" && root) {
      new MO(function (ms) { ms.forEach(function (m) { if (m.type === "childList") [].forEach.call(m.addedNodes, brandFill); else brandFill(m.target) }) })
        .observe(root, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: BRAND_ATTRS });
      brandFill(root);
    } }
  const phone = function () { return doc.defaultView && doc.defaultView.matchMedia ? doc.defaultView.matchMedia("(max-width: 700px)").matches : false };
  function setOpen(open) {
    if (!phone()) return;
    app.classList.toggle("shell-app-open", open);
    menu.setAttribute("aria-expanded", open ? "true" : "false");
    if (open && nav) { const f = [].filter.call(nav.querySelectorAll("a, button, select"), function (x) { return !x.closest("[hidden]") })[0]; if (f) f.focus() } else if (!open) menu.focus();
  }
  const store = function () { try { return doc.defaultView && doc.defaultView.localStorage } catch (e) { return null } };
  let shut = false; try { shut = !!(store() && store().getItem("shell.side") === "shut") } catch (e) {}
  let peekT = null;
  function setShut(v) {
    shut = v; app.classList.toggle("shell-app-shut", v); app.classList.remove("shell-app-peek");
    const w = v ? LABELS.side_show : LABELS.side_hide;
    if (!phone() && w) { menu.setAttribute("aria-label", w); menu.setAttribute("title", w); menu.setAttribute("aria-expanded", v ? "false" : "true") }
    try { if (store()) store().setItem("shell.side", v ? "shut" : "open") } catch (e) {}
    // what lays itself out by the sidebar (the drawer) does so again
    try { const w = doc.defaultView; if (w && typeof w.dispatchEvent === "function" && typeof w.Event === "function") w.dispatchEvent(new w.Event("resize")) } catch (e) {}
  }
  function hover(on)   /* not peek: that is the side panel's, below */ {
    if (peekT) { clearTimeout(peekT); peekT = null }
    if (on) { if (shut && !phone()) app.classList.add("shell-app-peek") }
    else peekT = setTimeout(function () { app.classList.remove("shell-app-peek") }, 250);   // a moment to cross to the sidebar
  }
  if (shut) setShut(true);
  menu.addEventListener("click", function () { if (phone()) setOpen(menu.getAttribute("aria-expanded") !== "true"); else setShut(!shut) });
  menu.addEventListener("mouseenter", function () { hover(true) });
  menu.addEventListener("mouseleave", function () { hover(false) });
  side.addEventListener("mouseenter", function () { if (app.classList.contains("shell-app-peek")) hover(true) });
  side.addEventListener("mouseleave", function () { hover(false) });
  side.addEventListener("click", function (e) { if (shut && e.target && e.target.closest && e.target.closest("a")) app.classList.remove("shell-app-peek") });   // picked: fold again
  scrim.addEventListener("click", function () { setOpen(false) });
  const esc = function (e) { if (e.key === "Escape" && app.classList.contains("shell-app-open") && !doc.querySelector(".shell-panel")) setOpen(false) };
  doc.addEventListener("keydown", esc);
  // a phone's floating press (Start a meeting) steps aside while the viewer scrolls down the list and comes back on the way up, as a
  // phone's apps do, so it never sits on a row's switch they are reading
  let lastY = 0;
  const onScroll = function () {
    const y = doc.defaultView ? doc.defaultView.scrollY : 0; top.classList.toggle("shell-scrolled", y > 0);
    if (Math.abs(y - lastY) > 8) { app.classList.toggle("shell-scrolling-down", y > lastY && y > 80); lastY = y }
  };
  if (doc.defaultView) doc.defaultView.addEventListener("scroll", onScroll, { passive: true });

  // a phone's bottom tab bar: the sidebar's first three entries, in the viewer's own order (pinning and moving set it), each its icon, its
  // label and the count the core keeps; then More, which opens the whole sidebar. The current page's tab is marked; a page further down
  // the list marks More. Hidden on wider screens (shell.css).
  let tabs = null;
  function drawTabs(n) {
    const bar = el("nav", "shell-tabbar"); bar.setAttribute("aria-label", LABELS.tabs || LABELS.menu);
    // the four primitives: the rest is one press away, behind the top bar's menu
    const items = [].slice.call(n.querySelectorAll(".shell-prims > li.shell-prim"));   // all four, one with nothing under it unlinked
    items.forEach(function (li) {
      const src = li.querySelector(".shell-prim-label"), h = src.getAttribute("href"), a = bar.appendChild(el(h ? "a" : "span", "shell-bar-item"));
      if (h) a.setAttribute("href", h); else { a.classList.add("shell-prim-empty"); a.setAttribute("aria-disabled", "true") }   // its prim's: nothing under it
      const ic = src.querySelector("svg"); if (ic) a.appendChild(ic.cloneNode(true));
      a.appendChild(el("span", "shell-bar-text", (src.querySelector(".shell-prim-text") || src).textContent));
      if (li.getAttribute("aria-current") === "page") a.classList.add("shell-bar-on");   // one aria-current a page: the sidebar's
    });
    if (tabs) tabs.parentNode.replaceChild(bar, tabs); else app.appendChild(bar);
    tabs = bar; app.classList.add("shell-app-tabbed");
  }
  function drawNav() {
    if (!model) return;
    const n = drawSidebar(doc, model, { active: active, href: opts.href, editable: !!opts.write });
    const ents = n.querySelector && n.querySelector(".shell-entries");
    if (ents && (model.use === "api" || model.use === "both")) {   // Workspace | Developer at the sidebar's top; Developer: its pages alone
      const onDev = active === "Shell:dev", sw = el("div", "shell-side-switch");
      const firstShown = model.entries.filter(function (e) { return e.pin === "shown" })[0];
      [[LABELS.workspace, firstShown && opts.href ? opts.href(firstShown) : "?", !onDev], [LABELS.developer, "?p=dev", onDev]].forEach(function (x) {
        const a = sw.appendChild(el("a", "shell-side-switch-tab", x[0])); a.setAttribute("href", x[1]); if (x[2]) a.setAttribute("aria-current", "true") });
      ents.parentNode.insertBefore(sw, ents);
      if (onDev) {
        Array.prototype.slice.call(ents.children).forEach(function (li) { if (!/shell-fixed/.test(li.className)) li.hidden = true });
        const dl = el("li", "shell-entry shell-shown"), da = dl.appendChild(el("a", "shell-entry-label")); da.setAttribute("href", "?p=dev"); dl.setAttribute("aria-current", "page");
        const dic = iconEl(doc, "default"); if (dic) da.appendChild(dic); da.appendChild(el("span", "shell-entry-text", (shellLabels().SENTENCES || {}).w_dev_title));
        ents.insertBefore(dl, ents.firstChild);
      }
    }
    if (ents && model.use !== "api" && active !== "Shell:dev" && !(model.onboard && model.onboard.done) && LABELS.onboard_me) {   // Onboard me: first, until its job is done
      const ol = el("li", "shell-entry shell-shown shell-onboard-entry"), oa = ol.appendChild(el("a", "shell-entry-label")); oa.setAttribute("href", "?p=onboard");
      if (active === "Shell:onboard") ol.setAttribute("aria-current", "page");
      const oic = iconEl(doc, "task"); if (oic) oa.appendChild(oic); oa.appendChild(el("span", "shell-entry-text", LABELS.onboard_me));
      ents.insertBefore(ol, ents.firstChild);
    }
    const foot = n.appendChild(el("div", "shell-side-foot"));
    const name = meName(viewer);   // the “me” row: their name, else their email; neither known: no name, never the missing mark
    const avatar = foot.appendChild(el("span", "shell-avatar", name ? Array.from(name)[0].toUpperCase() : ""));
    avatar.setAttribute("aria-hidden", "true");
    if (viewer && viewer.picture) {                                   // their account picture, else the first letter
      const img = el("img", "shell-avatar-img");
      img.setAttribute("src", viewer.picture); img.setAttribute("alt", ""); img.setAttribute("referrerpolicy", "no-referrer");
      if (img.addEventListener) img.addEventListener("error", function () { if (img.parentNode) img.parentNode.removeChild(img) });
      avatar.appendChild(img);
    }
    if (name) foot.appendChild(el("span", "shell-viewer", name));
    if (opts.testDoor && opts.go && testKnown && !testId && TSAY("test_try")) {   // a fresh test user, signed in in this tab; never from a test user (the door refuses one)
      const tb = foot.appendChild(el("button", "shell-icon-btn shell-test-try"));
      tb.type = "button"; tb.setAttribute("aria-label", TSAY("test_try")); tb.setAttribute("title", TSAY("test_try"));
      tb.appendChild(glyph(TRY_GLYPH));
      tb.addEventListener("click", function () { testSaid = null; testRun("try", tb, function (w) { testSaid = w; drawNav() }) });
    }
    if (testSaid) { const said = el("p", "shell-test-said", testSaid); said.setAttribute("role", "alert"); n.insertBefore(said, foot) }
    if (viewer && viewer.id) {   // New space: the viewer's own id; inside Settings' fold
      const sp = compose.refPress(doc, LABELS.ref_space, viewer.id, "space", "shell-side-ref"), sf = n.querySelector && n.querySelector(".shell-settings-fold");
      if (sf) { const li = el("li", "shell-fold-item shell-side-ref-item"); li.appendChild(sp); sf.insertBefore(li, sf.firstChild) } else n.insertBefore(sp, foot);
    }
    if (opts.signOut) {                                              // the Shell's own: whoever is signed in can sign out
      const out = foot.appendChild(el("button", "shell-icon-btn shell-signout"));   // an icon, its word as the tooltip and the label
      out.type = "button"; out.setAttribute("aria-label", LABELS.sign_out); out.setAttribute("title", LABELS.sign_out);
      out.appendChild(glyph(["M8 3.5H5.5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2H8", "M12.5 13.5L16 10l-3.5-3.5", "M16 10H8"]));
      out.addEventListener("click", function () { out.disabled = true; Promise.resolve(opts.signOut()).catch(function () { out.disabled = false }) });
    }
    // a pinned page's ✕ (on hover): unpinned at once, then the sidebar as the brain has it
    [].forEach.call(n.querySelectorAll ? n.querySelectorAll("li.shell-pinned > .shell-unpin") : [], function (x) {
      x.addEventListener("click", function (ev) {
        ev.preventDefault(); ev.stopPropagation();
        const id = x.parentNode.getAttribute("data-id"), ent = id ? pinnedEntry({ id: id }) : null;
        if (!ent || !model || !opts.write) return;
        const ops = unpinOps(model.pins, ent, model);
        model = toggled(model, ent, false); drawNav(); drawPin();
        const again = function () { return opts.pinned ? opts.pinned() : null };
        Promise.resolve(opts.write(ops)).then(again, again).catch(function () {});
      });
    });
    searchBox(n);
    arrange(n);
    const a0 = doc.activeElement, li0 = nav && a0 && nav.contains(a0) && a0.closest ? a0.closest("li[data-key]") : null;   // a redraw keeps the focus
    if (li0 && !refocus) refocus = [li0.getAttribute("data-key"), a0.classList.contains("shell-entry-opt") ? ".shell-entry-opt" : "a"];
    if (nav) nav.parentNode.replaceChild(n, nav); else side.appendChild(n);
    placeFold(n);
    drawTabs(n);
    nav = n;
    if (editor) drawEdit();
    if (refocus) { const f = n.querySelector('li[data-key="' + cssKey(refocus[0]) + '"] ' + refocus[1]); refocus = null; if (f) f.focus() }
  }
  // the viewer's own order: drag an item up or down, or Alt+Up / Alt+Down on it, or its menu's Move up and Move down; the menu also unpins
  // a pinned page and puts the packages' order back. The sidebar takes the new order at once, and one pin_order fact on the viewer's Pins
  // keeps it, so it is the same on every device
  let refocus = null, dragKey = null, menuOpen = null;
  function cssKey(k) { return String(k).replace(/["\\]/g, "\\$&") }
  function reorder(keys, focusKey, focusSel) {
    if (!model || !opts.write) return;
    model = Object.assign({}, model, applyOrder(model.entries, keys));
    refocus = focusKey ? [focusKey, focusSel || "a"] : null;
    drawNav();
    const ops = moveOps(model.pins, keys);
    const again = function () { return opts.pinned ? opts.pinned() : null };   // written or refused, the sidebar as the brain has it
    Promise.resolve(opts.write(ops)).then(again, again).catch(function () {});
  }
  function moved(key, by) {
    const keys = orderOf(model), i = keys.indexOf(key), j = i + by;
    if (i < 0 || j < 0 || j >= keys.length) return null;
    keys.splice(i, 1); keys.splice(j, 0, key); return keys;
  }
  function closeMenu() { if (menuOpen) { const m = menuOpen; menuOpen = null; if (m.parentNode) m.parentNode.removeChild(m); doc.removeEventListener("click", outside, true) } }
  function outside(e) { if (menuOpen && !menuOpen.contains(e.target) && !(e.target.closest && e.target.closest(".shell-entry-opt"))) closeMenu() }
  function arrange(n) {
    if (!opts.write || !model) return;
    Array.prototype.forEach.call(n.querySelectorAll(".shell-edit-open-btn"), function (b) {
      b.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); openEdit(b) });
    });
    Array.prototype.forEach.call(n.querySelectorAll("li[data-show] .shell-entry-show"), function (b) {   // Hidden's Show: back where it was
      const key = b.parentNode.getAttribute("data-show"), entry = (model.unpinned || []).filter(function (e) { return entryKey(e) === key })[0];
      if (!entry) return;
      b.addEventListener("click", function (e) {
        e.preventDefault(); e.stopPropagation(); b.disabled = true;
        const back = function () { return opts.pinned ? opts.pinned() : null };
        Promise.resolve(opts.write(showOps(model.pins, entry, model))).then(back, back).catch(function () {});
      });
    });
    Array.prototype.forEach.call(n.querySelectorAll("li[data-hide]"), function (li) {   // under More: a menu that only hides
      const entry = model.entries.filter(function (e) { return e.pin === "shown" && entryKey(e) === li.getAttribute("data-hide") })[0];
      if (entry) optionsFor(li, entry, null);
    });
    const items = Array.prototype.slice.call(n.querySelectorAll("li[data-key]"));
    items.forEach(function (li) {
      const key = li.getAttribute("data-key"), entry = model.entries.filter(function (e) { return movable(e) && orderKey(e) === key })[0];
      if (!entry) return;
      li.draggable = true;
      li.addEventListener("dragstart", function (e) { dragKey = key; li.classList.add("shell-dragging"); try { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", key) } catch (x) {} });
      li.addEventListener("dragend", function () { dragKey = null; li.classList.remove("shell-dragging"); items.forEach(function (o) { o.classList.remove("shell-drop-before", "shell-drop-after") }) });
      li.addEventListener("dragover", function (e) {
        if (!dragKey || dragKey === key) return;
        e.preventDefault();
        const r = li.getBoundingClientRect(), after = e.clientY > r.top + r.height / 2;
        items.forEach(function (o) { o.classList.remove("shell-drop-before", "shell-drop-after") });
        li.classList.add(after ? "shell-drop-after" : "shell-drop-before");
      });
      li.addEventListener("drop", function (e) {
        if (!dragKey || dragKey === key) return;
        e.preventDefault();
        const after = li.classList.contains("shell-drop-after"), keys = orderOf(model).filter(function (k) { return k !== dragKey });
        keys.splice(keys.indexOf(key) + (after ? 1 : 0), 0, dragKey);
        const k = dragKey; dragKey = null; reorder(keys, k);
      });
      li.addEventListener("keydown", function (e) {
        if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
        const keys = moved(key, e.key === "ArrowUp" ? -1 : 1);
        e.preventDefault();
        if (keys) reorder(keys, key, e.target && e.target.classList && e.target.classList.contains("shell-entry-opt") ? ".shell-entry-opt" : "a");
      });
      optionsFor(li, entry, key);
    });
  }
  // an entry's ⋯: Move up, Move down (where it has a place in the viewer's order), Unpin a pinned page, Hide a package's entry
  function optionsFor(li, entry, key) {
    const ob = li.appendChild(el("button", "shell-icon-btn shell-entry-opt"));
    ob.type = "button"; ob.setAttribute("aria-label", LABELS.item_options + ": " + entry.label); ob.setAttribute("title", LABELS.item_options);
    ob.setAttribute("aria-haspopup", "menu"); ob.setAttribute("aria-expanded", "false");
    ob.appendChild(glyph(["M5 10h.01", "M10 10h.01", "M15 10h.01"]));
    ob.addEventListener("click", function (e) {
      e.preventDefault(); e.stopPropagation();
      const was = menuOpen && menuOpen.parentNode === li; closeMenu(); if (was) return;
      const m = li.appendChild(el("div", "shell-entry-menu")); m.setAttribute("role", "menu");
      const acts = (key == null ? [] : [[LABELS.move_up, moved(key, -1)], [LABELS.move_down, moved(key, 1)]]).map(function (x) {
        return [x[0], x[1] ? function () { reorder(x[1], key, ".shell-entry-opt") } : null] });
      if (entry.pin === "shown" && LABELS.hide_entry) acts.push([LABELS.hide_entry, function () {   // into Hidden, under More
        const back = function () { return opts.pinned ? opts.pinned() : null };
        Promise.resolve(opts.write(unpinOps(model.pins, entry, model))).then(back, back).catch(function () {}) }]);
      if (entry.pin === "pinned") acts.push([LABELS.unpin_page, function () {
        const back = function () { return opts.pinned ? opts.pinned() : null };
        Promise.resolve(opts.write(unpinOps(model.pins, entry, model))).then(back, back).catch(function () {}) }]);
      if (entry.pin === "shown" && LABELS.into_more && LABELS.into_sidebar) {   // into More, and back out of it
        const a = arrangement(model), k = entryKey(entry), inMore = a.more.indexOf(k) >= 0;
        acts.push([inMore ? LABELS.into_sidebar : LABELS.into_more, function () {
          const main = a.main.filter(function (x) { return x !== k }), more = a.more.filter(function (x) { return x !== k });
          if (inMore) main.push(k); else more.unshift(k);
          arrangeTo(main, more, null) }]);
      }
      if (model.ordered) acts.push([LABELS.reset_order, function () {
        Promise.resolve(opts.write(moveOps(model.pins, orderOf(model).filter(function (k) { return k.indexOf(":") < 0 }))))
          .then(function () { return opts.pinned ? opts.pinned() : null }).catch(function () {}) }]);
      if (LABELS.edit_sidebar) acts.push([LABELS.edit_sidebar, function () { openEdit(ob) }]);
      acts.forEach(function (x) {
        const b = m.appendChild(el("button", "shell-entry-menu-item", x[0])); b.type = "button"; b.setAttribute("role", "menuitem");
        if (!x[1]) b.disabled = true;
        b.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); closeMenu(); if (x[1]) x[1]() });
      });
      m.addEventListener("keydown", function (ev) {
        const bs = Array.prototype.slice.call(m.querySelectorAll("button:not([disabled])")), i = bs.indexOf(doc.activeElement);
        if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); closeMenu(); ob.focus() }
        else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); ev.stopPropagation(); const nx = bs[(i + (ev.key === "ArrowDown" ? 1 : bs.length - 1)) % bs.length]; if (nx) nx.focus() }
      });
      menuOpen = m; ob.setAttribute("aria-expanded", "true");
      doc.addEventListener("click", outside, true);
      const first = m.querySelector("button:not([disabled])"); if (first) first.focus();
    });
  }
  // ── Edit sidebar: every entry in one place, in three parts: In sidebar, More, Hidden.
  // Drag a row by its grip (or Alt+Up / Alt+Down, or its arrows) within and across the first two; its switch hides or shows it
  // (a pinned page: unpins it). Each change is written at once, as the viewer, on their own Pins, and says so with an Undo.
  // Reset puts the packages' order and places back. Done (or Escape) closes it. Nothing here names a package or an entry.
  let editor = null, editFrom = null, editDrag = null, editSaid = null;
  function back() { return opts.pinned ? opts.pinned() : null }
  function say(text, undo) {   // the panel's status line: what the last change did, and Undo while it can
    editSaid = text ? { text: text, undo: undo || null } : null;
    if (editor) drawSaid();
  }
  function drawSaid() {
    const st = editor.querySelector(".shell-edit-said");
    while (st.firstChild) st.removeChild(st.firstChild);
    if (!editSaid) return;
    st.appendChild(el("span", "shell-edit-said-text", editSaid.text));
    if (editSaid.undo && LABELS.undo_last) {
      const u = st.appendChild(el("button", "shell-edit-undo", LABELS.undo_last)); u.type = "button";
      const undo = editSaid.undo;
      u.addEventListener("click", function () { u.disabled = true; send(undo(), SAID("sidebar_undone"), null) });
    }
  }
  function SAID(k, name) { return String((shellLabels().SENTENCES || {})[k] || "").replace("{name}", name == null ? "" : name) }
  function send(ops, said, undo) {
    if (!opts.write || !ops) return Promise.resolve();
    return Promise.resolve(opts.write(ops)).then(function () { say(said, undo); return back() },
      function () { say(SAID("sidebar_not_saved"), null); return back() }).catch(function () {});
  }
  function arrangeTo(main, more, name) {   // the new arrangement drawn at once, then written; Undo writes the one before
    const was = arrangement(model);
    model = rearranged(model, main, more);
    drawNav();
    return send(arrangeOps(model.pins, main, more, model), name ? SAID("sidebar_moved", name) : SAID("sidebar_moved_one"),
      function () { return arrangeOps(model.pins, was.main, was.more, model) });
  }
  function openEdit(from) {
    if (!model || !opts.write) return;
    closeMenu();
    editFrom = from || null;
    if (!editor) {
      editor = app.appendChild(el("div", "shell-edit"));
      editor.setAttribute("role", "dialog"); editor.setAttribute("aria-modal", "true"); editor.setAttribute("aria-labelledby", "shell-edit-title");
      const head = editor.appendChild(el("div", "shell-edit-head"));
      const t = head.appendChild(el("h2", "shell-edit-title", LABELS.edit_sidebar)); t.id = "shell-edit-title";
      const done = head.appendChild(el("button", "shell-edit-done", LABELS.done_editing || LABELS.close)); done.type = "button";
      done.addEventListener("click", closeEdit);
      editor.appendChild(el("div", "shell-edit-body"));
      const st = editor.appendChild(el("div", "shell-edit-said")); st.setAttribute("role", "status"); st.setAttribute("aria-live", "polite");
      editor.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeEdit() } });
      app.classList.add("shell-editing");
    }
    drawEdit();
    const f = editor.querySelector(".shell-edit-done"); if (f && f.focus) f.focus();
  }
  function closeEdit() {
    if (!editor) return;
    if (editor.parentNode) editor.parentNode.removeChild(editor);
    editor = null; editSaid = null; editDrag = null; app.classList.remove("shell-editing");
    if (editFrom && editFrom.isConnected && editFrom.focus) editFrom.focus();
    editFrom = null;
  }
  function drawEdit() {
    const body = editor.querySelector(".shell-edit-body"), keep = doc.activeElement && editor.contains(doc.activeElement) ? doc.activeElement : null;
    const keepKey = keep && keep.closest && keep.closest("[data-key]") ? [keep.closest("[data-key]").getAttribute("data-key"), keep.className] : null;
    while (body.firstChild) body.removeChild(body.firstChild);
    const a = arrangement(model), byKey = {};
    model.entries.forEach(function (e) { if (movable(e) || (e.pin === "shown" && e.more === true)) byKey[e.pin === "pinned" ? String(e.id) : entryKey(e)] = e });
    const off = (model.unpinned || []).filter(function (e) { return e && e.pin === "shown" });
    function part(title, keys, where, extra) {
      const sec = body.appendChild(el("section", "shell-edit-part"));
      const h = sec.appendChild(el("div", "shell-edit-part-head"));
      h.appendChild(el("h3", "shell-edit-part-title", title));
      if (extra) h.appendChild(extra);
      const ul = sec.appendChild(el("ul", "shell-edit-list")); ul.setAttribute("data-part", where);
      if (where !== "off") {   // a drop on the list's empty space puts it last there
        ul.addEventListener("dragover", function (e) { if (editDrag) e.preventDefault() });
        ul.addEventListener("drop", function (e) {
          if (!editDrag || e.target !== ul) return;
          e.preventDefault(); dropAt(editDrag, where, null, false);
        });
      }
      keys.forEach(function (k) { const e = where === "off" ? k : byKey[k]; if (e) ul.appendChild(row(e, where)) });
      return sec;
    }
    function row(entry, where) {
      const k = where === "off" ? entryKey(entry) : entry.pin === "pinned" ? String(entry.id) : entryKey(entry);
      const li = el("li", "shell-edit-row"); li.setAttribute("data-key", k); li.setAttribute("data-part", where);
      if (where !== "off") {
        const g = li.appendChild(el("span", "shell-edit-grip")); g.setAttribute("aria-hidden", "true");
        g.appendChild(glyph(["M7.5 5h.01", "M12.5 5h.01", "M7.5 10h.01", "M12.5 10h.01", "M7.5 15h.01", "M12.5 15h.01"]));
        li.draggable = true;
        li.addEventListener("dragstart", function (e) { editDrag = k; li.classList.add("shell-dragging"); try { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", k) } catch (x) {} });
        li.addEventListener("dragend", function () { editDrag = null; li.classList.remove("shell-dragging"); marks(null) });
        li.addEventListener("dragover", function (e) {
          if (!editDrag || editDrag === k) return;
          e.preventDefault();
          const r = li.getBoundingClientRect(); marks(li, e.clientY > r.top + r.height / 2);
        });
        li.addEventListener("drop", function (e) {
          if (!editDrag || editDrag === k) return;
          e.preventDefault(); e.stopPropagation(); dropAt(editDrag, where, k, li.classList.contains("shell-drop-after"));
        });
        li.addEventListener("keydown", function (e) {
          if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
          e.preventDefault(); step(k, e.key === "ArrowUp" ? -1 : 1, entry.label);
        });
      }
      const ic = iconEl(doc, entry.icon); if (ic) li.appendChild(ic);
      const named = entry.pin === "pinned" && entry.id && (!entry.label || entry.label === "\u2014") ? keptNames(doc)[String(entry.id)] : null;
      li.appendChild(el("span", "shell-edit-label", named || (entry.label && entry.label !== "\u2014" ? entry.label : entry.untitled || entry.label)));   // a nameless pinned page: the name it had when last opened here
      if (where !== "off") [[-1, LABELS.move_up, "M10 15.5v-11", "M5.5 9 10 4.5 14.5 9"], [1, LABELS.move_down, "M10 4.5v11", "M5.5 11 10 15.5 14.5 11"]].forEach(function (x) {
        const b = li.appendChild(el("button", "shell-icon-btn shell-edit-step")); b.type = "button";
        b.setAttribute("aria-label", x[1] + ": " + entry.label); b.setAttribute("title", x[1]);
        b.appendChild(glyph([x[2], x[3]]));
        if (!shifted(model, k, x[0])) b.disabled = true;
        b.addEventListener("click", function () { step(k, x[0], entry.label) });
      });
      const on = where !== "off", sw = li.appendChild(el("button", "shell-switch shell-edit-switch" + (on ? " shell-switch-on" : ""))); sw.type = "button";
      sw.setAttribute("role", "switch"); sw.setAttribute("aria-checked", on ? "true" : "false");
      sw.setAttribute("aria-label", (entry.pin === "pinned" ? LABELS.pinned_page : LABELS.show_entry) + ": " + entry.label);
      sw.appendChild(el("span", "shell-switch-knob"));
      sw.addEventListener("click", function () {
        sw.disabled = true;
        model = toggled(model, entry, !on); drawNav();   // at once: the row moves to Hidden (or back) and the sidebar with it
        if (entry.pin === "pinned") send(unpinOps(model.pins, entry, model), SAID("sidebar_unpinned", entry.label), function () { return pinOps(model.pins, String(entry.id), model) });
        else if (on) send(unpinOps(model.pins, entry, model), SAID("sidebar_hid", entry.label), function () { return showOps(model.pins, entry, model) });
        else send(showOps(model.pins, entry, model), SAID("sidebar_back", entry.label), function () { return unpinOps(model.pins, entry, model) });
      });
      return li;
    }
    function marks(li, after) {
      Array.prototype.forEach.call(body.querySelectorAll(".shell-drop-before, .shell-drop-after"), function (o) { o.classList.remove("shell-drop-before", "shell-drop-after") });
      if (li) li.classList.add(after ? "shell-drop-after" : "shell-drop-before");
    }
    function step(k, by, name) {
      const to = shifted(model, k, by);
      if (to) { arrangeTo(to[0], to[1], name).then(function () { refocusEdit(k, by < 0 ? 0 : 1) }) }
    }
    function dropAt(k, where, onKey, after) {
      marks(null); editDrag = null;
      const pinned = model.entries.some(function (e) { return e.pin === "pinned" && String(e.id) === k });
      if (pinned && where === "more") return;   // a pinned page stays in the sidebar
      const cur = arrangement(model), main = cur.main.filter(function (x) { return x !== k }), more = cur.more.filter(function (x) { return x !== k });
      const into = where === "more" ? more : main, i = onKey == null ? into.length : into.indexOf(onKey) + (after ? 1 : 0);
      into.splice(i < 0 ? into.length : i, 0, k);
      const e = byKey[k]; arrangeTo(main, more, e ? e.label : null);
    }
    const reset = el("button", "shell-edit-reset", LABELS.reset_order); reset.type = "button";
    reset.addEventListener("click", function () {
      const was = arrangement(model);
      send(resetOps(model.pins, model), SAID("sidebar_reset"), function () { return arrangeOps(model.pins, was.main, was.more, model) });
    });
    part(LABELS.in_sidebar, a.main, "main", reset);
    part(LABELS.more, a.more, "more", null);
    if (off.length) part(LABELS.hidden_entries + " \u00b7 " + off.length, off, "off", null);
    if (keepKey) { const f = body.querySelector('[data-key="' + cssKey(keepKey[0]) + '"] .' + String(keepKey[1]).split(" ")[0]); if (f && f.focus) f.focus() }
    if (editSaid) drawSaid();
  }
  function refocusEdit(k, i) {
    if (!editor) return;
    const bs = editor.querySelectorAll('[data-key="' + cssKey(k) + '"] .shell-edit-step');
    const b = bs[i] && !bs[i].disabled ? bs[i] : bs[1 - i]; if (b && b.focus) b.focus();
  }
  // one box at the top of the sidebar over the records the sidebar lists, as the core's search finds them; a row opens the record, the
  // last row asks the viewer's agent
  let lastQ = "";
  function searchBox(n) {
    if (!brain || typeof brain.search !== "function" || !model) return;
    const kinds = {}; (model.entries || []).forEach(function (e) { if (e.kind && !kinds[e.kind]) kinds[e.kind] = e.label });
    const box = el("div", "shell-search"), inp = box.appendChild(el("input", "shell-search-q")), list = box.appendChild(el("ul", "shell-search-list"));
    inp.type = "search"; inp.setAttribute("placeholder", LABELS.search); inp.setAttribute("aria-label", LABELS.search); inp.value = lastQ;
    list.hidden = true;
    let tm = null, turn0 = 0;
    const SAY = shellLabels().SENTENCES || {};
    // the results float over the page, as wide as their names need: fixed under the box, at least 420 px, never past the window
    function place() {
      const w = doc.defaultView, r = inp.getBoundingClientRect ? inp.getBoundingClientRect() : null;
      if (!w || !r || !list.style) return;
      const vw = w.innerWidth || 1024, wide = Math.min(Math.max(r.width, 420), vw - 16);
      list.style.position = "fixed"; list.style.top = Math.round(r.bottom + 4) + "px"; list.style.left = Math.round(Math.max(8, Math.min(r.left, vw - wide - 8))) + "px";
      list.style.width = Math.round(wide) + "px"; list.style.right = "auto";
    }
    function draw(q, rows, more) {
      place();
      while (list.firstChild) list.removeChild(list.firstChild);
      rows.slice(0, 12).forEach(function (x) {
        const li = list.appendChild(el("li", "")), a = li.appendChild(el("a", "shell-search-row"));
        a.setAttribute("href", opts.recordHref ? opts.recordHref(x.id) : "?o=" + encodeURIComponent(x.id));
        a.appendChild(el("span", "shell-search-name", x.name)); a.appendChild(el("span", "shell-search-kind", kinds[x.kind]));
      });
      if (more) list.appendChild(el("li", "shell-search-none shell-search-wait", LABELS.searching));   // the rest still coming
      else if (!rows.length) list.appendChild(el("li", "shell-search-none", LABELS.no_match));
      if (more) { list.hidden = false; return }
      const ask = list.appendChild(el("li", "")), ab = ask.appendChild(el("button", "shell-search-ask")); ab.type = "button";
      const text = String(SAY.search_agent || "").replace("{q}", () => q);
      ab.appendChild(el("span", "shell-search-name", LABELS.ask_agent)); ab.appendChild(el("span", "shell-search-kind", LABELS.copy));
      ab.addEventListener("click", function () { compose.copyOrShow(doc, text).then(function (ok) { if (ok) ab.lastChild.textContent = LABELS.copied }) });
      if (brain.openTable && SAY.layout_prompt) {
        const change = list.appendChild(el("li", "")).appendChild(el("button", "shell-search-ask"));
        change.type = "button";
        change.appendChild(el("span", "shell-search-name", SAY.layout_ask));
        const hint = change.appendChild(el("span", "shell-search-kind", LABELS.copy));
        change.addEventListener("click", () => {
          compose.copyOrShow(doc, SAY.layout_prompt.replace("{q}", () => q)).then(ok => { if (ok) hint.textContent = LABELS.copied });
        });
      }
      list.hidden = false;
    }
    inp.addEventListener("input", function () {
      const q = String(inp.value || "").trim(); lastQ = inp.value;
      if (tm) clearTimeout(tm);
      if (q.length < 2) { list.hidden = true; return }
      const mine = ++turn0;
      while (list.firstChild) list.removeChild(list.firstChild);   // while the core answers
      list.appendChild(el("li", "shell-search-none shell-search-wait", LABELS.searching)); place(); list.hidden = false;
      const shape = function (xs) {
        const seen = {};
        return (xs || []).filter(function (x) { return kinds[x.kind] && !seen[x.id] && (seen[x.id] = true) }).map(function (x) {
          const b = x.body || {}; return { id: x.id, kind: x.kind, name: String(b.name || b.title || b.native_meeting_id || x.id.slice(0, 8)) } });
      };
      let done = false;
      tm = setTimeout(function () {
        Promise.resolve(brain.search(q, Object.keys(kinds), function (part) { if (mine === turn0 && !done) draw(q, shape(part), true) })).then(function (xs) {
          if (mine !== turn0) return; done = true;
          draw(q, shape(xs));
        }, function () { if (mine === turn0) { done = true; draw(q, []) } });
      }, 250);
    });
    inp.addEventListener("keydown", function (e) { if (e.key === "Escape") { inp.value = ""; lastQ = ""; list.hidden = true } });
    inp.addEventListener("keydown", function (e) { if (e.key === "Escape" && !inp.value) setFind(false) });
    list.addEventListener("click", function (e) { if (rail() && e.target && e.target.closest && e.target.closest("a")) setFind(false) });   // a result opened: the floating box goes
    const brandEl = n.querySelector && n.querySelector(".shell-brand");
    if (brandEl) {   // hidden until asked (shell.css): a search press in the brand row shows it
      const fb = brandEl.appendChild(el("button", "shell-icon-btn shell-brand-find"));
      fb.type = "button"; fb.setAttribute("aria-label", LABELS.search); fb.setAttribute("title", LABELS.search);
      fb.setAttribute("aria-expanded", app.classList.contains("shell-app-find") ? "true" : "false");
      fb.appendChild(glyph(FIND_GLYPH));
      fb.addEventListener("click", function () { if (app.classList.contains("shell-app-find")) setFind(false); else openFind() });
    } else box.classList.add("shell-search-bare");   // no brand row to hold the press: the box stays in sight
    if (brandEl && brandEl.nextSibling) n.insertBefore(box, brandEl.nextSibling); else n.insertBefore(box, n.firstChild);
  }
  function setFind(on) {
    app.classList.toggle("shell-app-find", on);
    const fb = nav && nav.querySelector(".shell-brand-find"); if (fb) fb.setAttribute("aria-expanded", on ? "true" : "false");
  }
  function openFind() {   // the search box shown and focused (the brand's press, and a phone's top bar)
    setFind(true);
    const q = nav && nav.querySelector(".shell-search-q"); if (q && q.focus) q.focus();
  }
  const ready = Promise.all([
    model ? model : modelLater ? modelLater.catch(function () { return null }) : Promise.resolve().then(function () { return sidebar(brain) }).catch(function () { return null }),
    viewer ? viewer : Promise.resolve().then(function () { return brain.ask ? brain.ask("viewer") : null }).catch(function () { return null }),
  ]).then(function (r) { model = r[0]; viewer = r[1]; if (model) setTheme(model.theme); if (live) { drawNav(); drawPin(); carry() } });
  // the name for {brand} where the service keeps it: the viewer's own, when the last save of it did not land; and a person's very first
  // load (no Pins yet) under a face takes that face's brand name as theirs, once, so the bots their calendar sends go in under that name
  // too. Someone with Pins already is never named by the address they open
  const modelIn = ready;   // the frame's sidebar read, by a name no page's own ready() hides
  ready.then(function () {
    if (!model || !opts.write) return;
    const own = brandOwn(), face = brandFace();
    if (own) { if (own !== model.brand_saved) return brandSave(own); return }
    if (model.brand_set || !face || typeof model.pins === "string") return;
    return opts.write(brandNameOps(null, face)).then(function (res) {
      const made = res && res.results && res.results[0];
      if (typeof model.pins !== "string" && made && made.id) model.pins = String(made.id);
      model.brand_own = face; model.brand_set = true; return brandSave(face);
    });
  }).then(null, function () {});

  // the theme: applied now, and again when the system's changes while the viewer follows it
  let theme = "system";
  const mq = doc.defaultView && doc.defaultView.matchMedia ? doc.defaultView.matchMedia("(prefers-color-scheme: dark)") : null;
  const onSystem = function () { if (theme === "system") applyTheme(doc, theme) };
  if (mq && mq.addEventListener) mq.addEventListener("change", onSystem);
  function setTheme(t) { theme = THEMES.indexOf(t) >= 0 ? t : "system"; applyTheme(doc, theme) }

  // what the viewer sets the app up for, asked once; the answer is theirs (a use fact on their Pins) and decides what they see first: the
  // workspace, the Developer side, or both with a switch. Change it in Settings.
  function use(o) {
    if (stopPage) { stopPage(); stopPage = null }
    ++turn; active = "Shell:use"; drawNav(); setCrumbs([]);
    if (phone()) setOpen(false);
    clear();
    const SAY = shellLabels().SENTENCES || {};
    const page = content.appendChild(el("div", "shell-settings shell-use"));
    page.appendChild(el("h1", null, (shellLabels().SENTENCES || {}).w_use_title));
    page.appendChild(el("p", "shell-lede", SAY.use_lede));
    const grid = page.appendChild(el("div", "shell-use-grid"));
    let pick = model && model.use;
    const cards = USES.map(function (u) {
      const b = grid.appendChild(el("button", "shell-set-card shell-use-card")); b.type = "button"; b.setAttribute("aria-pressed", u === pick ? "true" : "false");
      b.appendChild(el("span", "shell-set-title", (u === "both" ? LABELS.use_both : (shellLabels().SENTENCES || {})["w_use_" + u])));
      b.appendChild(el("span", "shell-setting-sub", SAY["use_" + u]));
      const ul = b.appendChild(el("ul", "shell-use-sees"));
      String(SAY["use_" + u + "_sees"] || "").split("|").forEach(function (x) { if (x) ul.appendChild(el("li", null, x)) });
      b.addEventListener("click", function () { pick = u; cards.forEach(function (c, i) { c.setAttribute("aria-pressed", USES[i] === u ? "true" : "false") }); go.disabled = false });
      return b;
    });
    const own = grid.appendChild(el("a", "shell-set-card shell-use-card shell-use-own"));   // a firm on its own servers: the self-hosted page
    own.setAttribute("href", "?p=selfhost");
    own.appendChild(el("span", "shell-set-title", (shellLabels().SENTENCES || {}).w_use_own)); own.appendChild(el("span", "shell-setting-sub", SAY.use_own));
    page.appendChild(el("p", "shell-setting-sub", SAY.use_hint));
    const row = page.appendChild(el("div", "shell-edit-row"));
    const go = row.appendChild(el("button", "shell-ref-move shell-ref-move-main", LABELS.use_continue)); go.type = "button"; go.disabled = !pick;
    const said = page.appendChild(el("p", "shell-fileto-said")); said.hidden = true;
    go.addEventListener("click", function () {
      if (!pick || !opts.write) return; go.disabled = true;
      opts.write(useOps(model && model.pins, pick)).then(function () {
        try { localStorage.setItem("shell.use.asked", "1") } catch (e) {}
        location.href = pick === "api" ? "?p=dev" : "?p=start" },
        function () { go.disabled = false; said.textContent = LABELS.not_moved || ""; said.hidden = false });
    });
  }

  // the Developer side, for now one page: your API key and a first bot, then the docs
  function dev(o) {
    if (stopPage) { stopPage(); stopPage = null }
    ++turn; active = "Shell:dev"; drawNav(); setCrumbs([]);
    if (phone()) setOpen(false);
    clear();
    const SAY = shellLabels().SENTENCES || {};
    try { localStorage.setItem("shell.start.dev", "1") } catch (e) {}
    const page = content.appendChild(el("div", "shell-settings shell-dev"));
    { const bk = page.appendChild(el("a", "shell-back", "\u2190 " + ((shellLabels().SENTENCES || {}).w_use_api || ""))); bk.setAttribute("href", "?p=use") }   // back to the choice
    page.appendChild(el("h1", null, (shellLabels().SENTENCES || {}).w_dev_title));
    { const lede = page.appendChild(el("p", "shell-lede", compose.withPlatforms(SAY.dev_lede, null, SAY.platforms_or)));   // the services from Platforms' one table (compose.platformsOf); none: no list
      const at = turn; compose.platformsOf(brain).then(function (t) { if (t && at === turn) lede.textContent = compose.withPlatforms(SAY.dev_lede, t, SAY.platforms_or) }) }
    DEV_STEPS.forEach(function (k, i) {
      const c = page.appendChild(el("section", "shell-set-card shell-start-card")), hd = c.appendChild(el("div", "shell-start-head"));
      hd.appendChild(el("span", "shell-start-num", String(i + 1))); hd.appendChild(el("h2", "shell-set-title", SAY["w_" + k]));
      c.appendChild(el("p", "shell-setting-sub", SAY[k]));
      devStep(c, k, function () {});
    });
  }
  // one Developer step's press (Dev page and Set up): the bot's request to copy, else its link out; done(k) when pressed
  const DEV_STEPS = ["dev_key", "dev_bot", "dev_hook", "dev_docs"];
  function devStep(c, k, done) {
    const SAY = shellLabels().SENTENCES || {};
    const LINK = { dev_key: SAY.link_api_key, dev_hook: SAY.link_webhooks, dev_docs: SAY.link_docs };
    if (k === "dev_bot") { const pre = c.appendChild(el("pre", "shell-setting-code")); pre.textContent = SAY.dev_bot_code;
      const cp = c.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
      cp.addEventListener("click", function () { done(k); compose.copyOrShow(doc, SAY.dev_bot_code).then(function (ok) { if (ok) cp.textContent = LABELS.copied }) }) }
    if (LINK[k]) { const a = c.appendChild(el("a", "shell-setting-act", SAY["w_" + k + "_go"] || LABELS[k + "_go"])); a.setAttribute("href", LINK[k]); a.setAttribute("target", "_blank"); a.setAttribute("rel", "noopener");
      a.addEventListener("click", function () { done(k) }) }
  }

  // a firm on its own servers. Three ways to run it, each with its quickstart and docs, and what a security review asks first. Reads and
  // writes nothing.
  function selfhost() {
    if (stopPage) { stopPage(); stopPage = null }
    ++turn; active = "Shell:selfhost"; drawNav(); setCrumbs([]);
    if (phone()) setOpen(false);
    clear();
    const SAY = shellLabels().SENTENCES || {};
    const page = content.appendChild(el("div", "shell-settings shell-selfhost"));
    { const bk = page.appendChild(el("a", "shell-back", "\u2190 " + (SAY.w_use_own || ""))); bk.setAttribute("href", "?p=use") }
    page.appendChild(el("h1", null, SAY.w_selfhost_title));
    page.appendChild(el("p", "shell-lede", SAY.selfhost_lede));
    const grid = page.appendChild(el("div", "shell-use-grid"));
    ["compose", "helm", "openshift"].forEach(function (k) {
      const c = grid.appendChild(el("section", "shell-set-card shell-use-card"));
      c.appendChild(el("h2", "shell-set-title", SAY["w_sh_" + k]));
      c.appendChild(el("p", "shell-setting-sub", SAY["sh_" + k]));
      const pre = c.appendChild(el("pre", "shell-setting-code")); pre.textContent = SAY["sh_" + k + "_code"];
      const row = c.appendChild(el("div", "shell-edit-row"));
      const cp = row.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
      cp.addEventListener("click", function () { compose.copyOrShow(doc, SAY["sh_" + k + "_code"]).then(function (ok) { if (ok) cp.textContent = LABELS.copied }) });
      const a = row.appendChild(el("a", "shell-setting-act", SAY.w_dev_docs_go || LABELS.dev_docs_go)); a.setAttribute("href", SAY["link_sh_" + k]); a.setAttribute("target", "_blank"); a.setAttribute("rel", "noopener");
    });
    const rv = page.appendChild(el("section", "shell-set-card"));
    rv.appendChild(el("h2", "shell-set-title", SAY.w_sh_review));
    const ul = rv.appendChild(el("ul", "shell-use-sees"));
    ["sh_licence", "sh_records", "sh_egress", "sh_unit"].forEach(function (k) { ul.appendChild(el("li", null, SAY[k])) });
    const go = page.appendChild(el("a", "shell-ref-move shell-ref-move-main", SAY.w_sh_call)); go.setAttribute("href", SAY.link_sh_call); go.setAttribute("target", "_blank"); go.setAttribute("rel", "noopener");
  }

  // Onboard me: three steps. Connect your agent (this brain's MCP address); paste it one line (the onboard_me job, filed once per
  // person, its id kept on their Pins); wait. The page follows the job: its agent took it (connected), what it is doing (its beats),
  // done (its summary), and the sidebar's Onboard me goes once it is done
  function onboard() {
    if (stopPage) { stopPage(); stopPage = null }
    ++turn; active = "Shell:onboard"; drawNav(); setCrumbs([]);
    if (phone()) setOpen(false);
    clear();
    const mine = turn, SAY = shellLabels().SENTENCES || {}, page = content.appendChild(el("div", "shell-settings shell-onboard"));
    page.appendChild(el("h1", null, SAY.onboard_title));
    page.appendChild(el("p", "shell-lede", SAY.onboard_lede));
    // no AI agent: no dead end: the first list works without one. Its address once the sidebar's whole model is in (a page opened straight
    // at ?p=onboard is drawn before it), here and on the way on once done
    const na = page.appendChild(el("p", "shell-setting-sub shell-onboard-none")); na.hidden = true;
    let agentOn = false;   // once an agent took the job, the way on without one is not said
    function homeHref() {
      const e = model && model.entries ? model.entries.filter(function (x) { return x.pin === "shown" })[0] : null;
      return e && opts.href ? opts.href(e) : null;
    }
    function fillHome() {
      const h = homeHref(); if (!h) return false;
      if (SAY.onboard_no_agent && !na.firstChild) {
        na.appendChild(doc.createTextNode(SAY.onboard_no_agent + " "));
        na.appendChild(el("a", null, SAY.onboard_no_agent_go || SAY.onboard_home)).setAttribute("href", h); na.hidden = agentOn;
      }
      if (home) home.setAttribute("href", h);
      return true;
    }
    function step(num, title, sub) {
      const c = page.appendChild(el("section", "shell-set-card shell-start-card")), hd = c.appendChild(el("div", "shell-start-head"));
      hd.appendChild(el("span", "shell-start-num", String(num))); hd.appendChild(el("h2", "shell-set-title", title));
      const badge = hd.appendChild(el("span", "shell-start-badge", LABELS.to_do));
      if (sub) c.appendChild(el("p", "shell-setting-sub", sub));
      return { box: c, badge: badge };
    }
    function mark(st, on) { st.badge.textContent = on ? LABELS.done_step : LABELS.to_do; st.badge.className = "shell-start-badge" + (on ? " shell-start-ok" : "") }
    function fold(st, on) { [].forEach.call(st.box.children, function (k, n) { if (n > 0) k.hidden = !!on }) }
    function copyRow(box, label, text, code) {
      const r = box.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text"));
      if (label) tx.appendChild(el("span", "shell-setting-label", label));
      const said = tx.appendChild(el("div", "shell-setting-sub" + (code ? " shell-setting-code" : ""), text));
      const cp = r.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
      cp.addEventListener("click", function () {
        const t = said.textContent; if (!t || cp.disabled) return;
        compose.copyOrShow(doc, t).then(function (ok) { if (ok) { cp.textContent = LABELS.copied; setTimeout(function () { cp.textContent = LABELS.copy }, 1500) } });
      });
      return { row: r, text: said, press: cp };
    }
    // 1. connect: the address, how in Claude, and Claude Code's one line
    const s1 = step(1, SAY.onboard_connect, SAY.onboard_connect_how);
    const origin = typeof location !== "undefined" && /^https?:$/.test(location.protocol) ? location.origin : "";
    if (origin) {
      copyRow(s1.box, LABELS.connector, origin + "/mcp", true);
      s1.box.appendChild(el("p", "shell-setting-sub", SAY.start_agent_how));
      copyRow(s1.box, LABELS.claude_code, "claude mcp add --transport http vexa " + origin + "/mcp", true);
      if (SAY.codex_line && LABELS.codex_cli) copyRow(s1.box, LABELS.codex_cli, SAY.codex_line.split("{mcp}").join(origin + "/mcp"), true);
      if (SAY.codex_app_how && LABELS.codex_app) howRow(s1.box, LABELS.codex_app, SAY.codex_app_how.split("{mcp}").join(origin + "/mcp"));
    }
    // 2. the one line: the job's id and what to do with it; while it is filed, the press waits
    const s2 = step(2, SAY.onboard_send, SAY.onboard_send_how);
    const line = copyRow(s2.box, null, SAY.ref_wait || "", true); line.press.disabled = true;
    // 3. wait: what the agent is doing, from its job
    const s3 = step(3, SAY.onboard_wait, SAY.onboard_wait_how);
    const now0 = s3.box.appendChild(el("p", "shell-onboard-state", "")), said = s3.box.appendChild(el("p", "shell-setting-sub shell-onboard-said", ""));
    const home = opts.href ? s3.box.appendChild(el("a", "shell-setting-act shell-setting-main shell-onboard-home", SAY.onboard_home)) : null;
    if (home) home.hidden = true;
    // what it did, on the fly: each line the agent said, kept for this job in this browser; the last one is what it does now
    const logL = s3.box.insertBefore(el("ul", "shell-onboard-log"), said); logL.hidden = true;
    let jobId = null, logged = [], doneNow = false;
    function logOf(id) {
      try { const a = JSON.parse(localStorage.getItem("shell.onboard.log:" + id) || "[]"); return Array.isArray(a) ? a.filter(function (x) { return typeof x === "string" && x }).slice(-8) : [] }
      catch (e) { return [] }
    }
    function logSay(line, state) {
      if (line && logged[logged.length - 1] !== line) {
        logged.push(String(line).slice(0, 200)); logged = logged.slice(-8);
        try { if (jobId) localStorage.setItem("shell.onboard.log:" + jobId, JSON.stringify(logged)) } catch (e) {}
      }
      while (logL.firstChild) logL.removeChild(logL.firstChild);
      logged.forEach(function (x, i) { logL.appendChild(el("li", i === logged.length - 1 && state !== "done" ? "shell-onboard-now" : "shell-onboard-did", x)) });
      logL.hidden = !logged.length;
    }
    // what is in the brain now, and where: for each Type the Shell's words name (onboard_filed_kinds) that has a list here, its count and
    // its newest three, each a link; a Type with none yet is not drawn, so the block grows as the agent files
    const filed = s3.box.insertBefore(el("div", "shell-onboard-filed"), home); filed.hidden = true;
    let filedAt = 0, filedN = 0, newest = {};
    function kindsOf() {
      return String(SAY.onboard_filed_kinds || "").split("|").map(function (k) { return k.trim() }).filter(function (k) { return /^[A-Z][A-Za-z0-9]{0,40}$/.test(k) }).slice(0, 4);
    }
    function entryOf(k) {
      return k && model && model.entries ? model.entries.filter(function (e) { return e.kind === k && (e.pin === "shown" || e.pin === "pinned") })[0] || null : null;
    }
    function countOf(a) {
      const bs = a && Array.isArray(a.buckets) ? a.buckets : null; if (!bs) return null;
      let n = 0; for (let i = 0; i < bs.length; i++) { const x = bs[i] && bs[i].n; if (typeof x !== "number" || !isFinite(x)) return null; n += x }
      return { n: n, more: a.partial === true };
    }
    // the viewer's own record is not something the agent filed: its kind, read once, takes one off that kind's count
    let selfP = null;
    function selfOf() {
      if (selfP) return selfP;
      const idP = viewer && viewer.id ? Promise.resolve(String(viewer.id)) : Promise.resolve(brain.whoami()).then(function (w) { return String(w && callerOf(w) || "") }, function () { return "" });
      selfP = idP.then(function (id) {
        if (!id) return { id: "", kind: "" };
        return Promise.resolve(brain.v1("/node/" + encodeURIComponent(id) + "?facts_limit=1&links_limit=1"))
          .then(function (n) { const b = bodyOf(n && n.body); return { id: id, kind: b && b.kind ? String(b.kind) : "" } }, function () { return { id: id, kind: "" } });
      });
      return selfP;
    }
    function lookFiled(force) {
      if (!here() || !brain || typeof brain.v1 !== "function" || (!force && Date.now() - filedAt < 10000)) return;
      filedAt = Date.now();
      const ks = kindsOf().filter(entryOf);
      selfOf().then(function (me) {
        return Promise.all(ks.map(function (k) {
          return Promise.all([
            Promise.resolve(brain.v1("/tally?kind=" + encodeURIComponent(k))).then(countOf, function () { return null }),
            Promise.resolve(brain.v1("/find?kind=" + encodeURIComponent(k) + "&lim=4")).then(function (f) { return (f && f.results) || [] }, function () { return [] }),
          ]).then(function (x) {
            const n = x[0] && me.kind === k ? { n: Math.max(0, x[0].n - 1), more: x[0].more } : x[0];
            return { kind: k, n: n, recs: x[1].filter(function (r) { return r && String(r.id) !== me.id }) };
          });
        }));
      }).then(function (rows) { if (here()) drawFiled(rows) });
    }
    function drawFiled(rows) {
      while (filed.firstChild) filed.removeChild(filed.firstChild);
      filedN = 0; newest = {};
      const have = rows.filter(function (r) { return (r.n ? r.n.n : r.recs.length) > 0 });
      filed.hidden = !have.length;
      if (have.length) {
        filed.appendChild(el("h3", "shell-onboard-sub", SAY.onboard_filed));
        have.forEach(function (r) {
          const e = entryOf(r.kind), n = r.n ? r.n.n : r.recs.length; filedN += n;
          const row = filed.appendChild(el("div", "shell-onboard-row"));
          const a = row.appendChild(el("a", "shell-onboard-count", e.label + " \u00b7 " + n + (r.n && r.n.more ? "+" : "")));
          if (opts.href) a.setAttribute("href", opts.href(e));
          const names = row.appendChild(el("span", "shell-onboard-names"));
          r.recs.slice(0, 3).forEach(function (rec) {
            const b = bodyOf(rec && rec.body) || {}, nm = String(b.name || b.title || "").trim().slice(0, 60);
            if (!nm || !rec.id) return;
            if (names.firstChild) names.appendChild(doc.createTextNode(", "));
            names.appendChild(el("a", null, nm)).setAttribute("href", "?o=" + encodeURIComponent(String(rec.id)));
            if (!newest[r.kind]) newest[r.kind] = nm;
          });
        });
        if (SAY.onboard_filed_why) filed.appendChild(el("p", "shell-setting-sub", SAY.onboard_filed_why));
      }
      drawNext();
    }
    // what to try next: once something is filed, one tip at a time; its own press or “Next tip” moves on, and what was passed is kept in
    // this browser
    const next = page.appendChild(el("section", "shell-set-card shell-start-card shell-onboard-next")); next.hidden = true;
    const TIPS_KEY = "shell.onboard.tips";
    function tipsSeen() { try { const a = JSON.parse(localStorage.getItem(TIPS_KEY) || "[]"); return Array.isArray(a) ? a : [] } catch (e) { return [] } }
    function tipPassed(id) { const a = tipsSeen(); if (a.indexOf(id) < 0) a.push(id); try { localStorage.setItem(TIPS_KEY, JSON.stringify(a)) } catch (e) {} drawNext() }
    function tipsNow() {
      const ks = kindsOf(), first = entryOf(ks[0]), name = newest[ks[2]] || newest[ks[1]], out = [];
      if (first && opts.href && SAY.onboard_tip_call) out.push({ id: "first", draw: function (box) {
        box.appendChild(el("p", "shell-setting-sub", SAY.onboard_tip_call));
        const a = box.appendChild(el("a", "shell-setting-act shell-setting-main", String(SAY.onboard_tip_open || "{list}").split("{list}").join(first.label)));
        a.setAttribute("href", opts.href(first)); a.addEventListener("click", function () { tipPassed("first") });
      } });
      if (SAY.onboard_tip_calendar) out.push({ id: "calendar", draw: function (box) {
        box.appendChild(el("p", "shell-setting-sub", SAY.onboard_tip_calendar));
        Promise.resolve(calendarRow(box, function () { drawNext() }, true)).then(function (on) { if (on && here()) tipPassed("calendar") });
      } });
      if (name && SAY.onboard_tip_research && SAY.onboard_tip_research_line) out.push({ id: "research", draw: function (box) {
        box.appendChild(el("p", "shell-setting-sub", SAY.onboard_tip_research));
        copyRow(box, null, SAY.onboard_tip_research_line.split("{name}").join(name), true);
      } });
      return out;
    }
    let tipOn = null;   // the tip drawn now: redrawn only when it changes, so a calendar row is not asked again every look
    function drawNext() {
      if (!here()) return;
      const seen = tipsSeen(), tips = tipsNow(), tip = tips.filter(function (t) { return seen.indexOf(t.id) < 0 })[0];
      const all = ["first", "calendar", "research"].every(function (id) { return seen.indexOf(id) >= 0 });
      const hide = !(filedN || doneNow) || (!tip && !all), now = hide ? null : tip ? tip.id : "done";
      if (now === tipOn && next.hidden === hide) return;
      tipOn = now; next.hidden = hide;
      while (next.firstChild) next.removeChild(next.firstChild);
      if (hide) return;
      next.appendChild(el("div", "shell-start-head")).appendChild(el("h2", "shell-set-title", SAY.onboard_next));
      if (!tip) { next.appendChild(el("p", "shell-setting-sub", SAY.onboard_tips_done)); return }
      tip.draw(next);
      const b = next.appendChild(el("button", "shell-setting-act shell-onboard-skip", SAY.onboard_next_skip)); b.type = "button";
      b.addEventListener("click", function () { tipPassed(tip.id) });
    }
    onModel = null;
    if (!fillHome()) {
      onModel = function () { if (mine !== turn || fillHome()) onModel = null };
      Promise.resolve(modelIn).then(function () { if (onModel) onModel() });
    }
    let alive = true, timer = null, wrote = false;
    stopPage = function () { alive = false; if (timer) clearTimeout(timer) };
    const here = function () { return alive && mine === turn };
    function show(st) {
      const on = st.state === "working" || st.state === "asking" || st.state === "stopped" || st.state === "done";
      mark(s1, on || st.state === "failed"); mark(s2, on || st.state === "failed"); mark(s3, st.state === "done");
      // a done step folds to its head, so what the agent is doing is in view; the line stays open while it has to be pasted again
      fold(s1, on || st.state === "failed"); fold(s2, st.state === "working" || st.state === "asking" || st.state === "done");
      agentOn = on || st.state === "failed"; na.hidden = agentOn || !na.firstChild;
      if (on) try { localStorage.setItem("shell.start.agent", "1") } catch (e) {}   // the agent connected: Set up's agent step too
      now0.textContent = SAY["onboard_" + st.state] || SAY.onboard_waiting || "";
      logSay(on && st.state !== "done" ? st.said : "", st.state);   // once done, its summary says it
      said.textContent = st.state === "done" || st.state === "failed" ? st.summary : logged.length ? "" : st.said; said.hidden = !said.textContent;
      doneNow = st.state === "done";
      if (on) lookFiled(st.state === "done");
      if (home) home.hidden = st.state !== "done";
      if (st.state === "done" && !wrote && opts.write && model) {   // once: the sidebar's Onboard me goes
        wrote = true; const job = model.onboard && model.onboard.job;
        if (job) opts.write(onboardOps(model.pins, job, true)).then(function () { model.onboard = { job: job, done: true }; drawNav() }, function () { wrote = false });
      }
    }
    function look(id) {
      if (!here()) return;
      Promise.resolve(brain.v1("/node/" + encodeURIComponent(id) + "?facts_limit=1&links_limit=1")).then(function (n) {
        let b = n && n.body; if (typeof b === "string") try { b = JSON.parse(b) } catch (e) { b = null }
        if (here()) show(onboardState(b, Date.now()));
        return b && (b.stage === "done" || b.stage === "failed");
      }, function () { return false }).then(function (end) { if (here() && !end) timer = setTimeout(function () { look(id) }, 4000) });
    }
    function ready(id) {
      jobId = id; logged = logOf(id);
      line.text.textContent = String(SAY.onboard_line || "{job}").replace("{job}", id); line.press.disabled = false;
      show({ state: "waiting", said: "", summary: "" }); look(id);
    }
    const kept = model && model.onboard && model.onboard.job;
    if (kept) { ready(kept); return Promise.resolve() }
    const meP = viewer && viewer.id ? Promise.resolve(viewer.id) : Promise.resolve(brain.whoami()).then(function (w) { return callerOf(w) });
    return meP.then(function (me) {
      if (!me || !here()) return;
      return Promise.resolve(brain.tool("onboard_me", {})).then(function (j) {
        const id = toolResultId(j); if (!here()) return;
        if (!id) { line.text.textContent = SAY.onboard_not_filed || ""; return }
        if (opts.write && model) opts.write(onboardOps(model.pins, id, false)).then(function () { model.onboard = { job: id, done: false } }, function () {});
        ready(id);
      }, function () { if (here()) line.text.textContent = SAY.onboard_not_filed || "" });
    }).catch(function () {});
  }

  function start(o) {
    if (stopPage) { stopPage(); stopPage = null }
    o = o || {};
    ++turn; active = "Shell:start"; drawNav(); setCrumbs([]);
    if (phone()) setOpen(false);
    clear();
    const page = content.appendChild(el("div", "shell-settings"));
    const SAY = shellLabels().SENTENCES || {};
    if (model && model.use) { const bk = page.appendChild(el("a", "shell-back", "\u2190 " + (model.use === "both" ? LABELS.use_both : SAY["w_use_" + model.use] || ""))); bk.setAttribute("href", "?p=use") }   // back to the choice
    page.appendChild(el("h1", null, LABELS.set_up));
    page.appendChild(el("p", "shell-lede", SAY.start_lede));
    const tally = page.appendChild(el("p", "shell-start-tally", ""));
    const state = {};
    function mark(key, done) {   // a card's Done / To do, and the count on top; all three: Set up leaves the sidebar
      state[key] = !!done;
      const c = cards[key]; if (c) { c.badge.textContent = done ? LABELS.done_step : LABELS.to_do; c.badge.className = "shell-start-badge" + (done ? " shell-start-ok" : "");
        c.box.className = "shell-set-card shell-start-card" + (done ? " shell-start-folded" : "") }   // a done step folds to its one line; a press on it opens it
      const keys = Object.keys(cards), n = keys.filter(function (k) { return state[k] }).length;
      tally.textContent = String(SAY.steps_done || "").replace("{n}", String(n)).replace("{m}", String(keys.length));
      if (n === keys.length) { try { localStorage.setItem("shell.start.done", "1") } catch (e) {} }
    }
    const cards = {};
    function card(key, num, title, sub) {
      const c = page.appendChild(el("section", "shell-set-card shell-start-card")), hd = c.appendChild(el("div", "shell-start-head"));
      hd.appendChild(el("span", "shell-start-num", String(num)));
      hd.appendChild(el("h2", "shell-set-title", title));
      const badge = hd.appendChild(el("span", "shell-start-badge", LABELS.to_do));
      hd.addEventListener("click", function () { if (/shell-start-folded|shell-start-opened/.test(c.className)) c.className = c.className.indexOf("shell-start-folded") >= 0 ? c.className.replace("shell-start-folded", "shell-start-opened") : c.className.replace("shell-start-opened", "shell-start-folded") });
      if (sub) c.appendChild(el("p", "shell-setting-sub", sub));
      cards[key] = { box: c, badge: badge }; return c;
    }
    function copyRow(c, label, text, code) {
      const r = c.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text"));
      if (label) tx.appendChild(el("span", "shell-setting-label", label));
      tx.appendChild(el("div", "shell-setting-sub" + (code ? " shell-setting-code" : ""), text));
      const cp = r.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
      cp.addEventListener("click", function () {
        const done = function () { cp.textContent = LABELS.copied; setTimeout(function () { cp.textContent = LABELS.copy }, 1500) };
        compose.copyOrShow(doc, text).then(function (ok) { if (ok) done() });
      });
      return r;
    }
    // 1. the calendar: done once a calendar connection is live
    const use = model && model.use;
    if (use === "both") page.appendChild(el("h2", "shell-start-group", LABELS.workspace));   // both: two groups
    if (use !== "api") {   // building on the API alone: the Developer steps only
    // 1. name it: the workspace's name and the viewer's role; done once said
    const nm = card("name", 1, LABELS.name_it, SAY.start_name);
    {
      const f = nm.appendChild(el("form", "shell-start-send")), inp = f.appendChild(el("input", "shell-start-input"));
      inp.type = "text"; inp.maxLength = 80; inp.required = true; inp.setAttribute("aria-label", SAY.w_workspace_name); inp.setAttribute("placeholder", SAY.w_workspace_name);
      const sel = f.appendChild(el("select", "shell-create-select")); sel.setAttribute("aria-label", LABELS.your_role);
      ROLES.forEach(function (r) { const op = sel.appendChild(el("option", null, SAY["role_" + r])); op.value = r });
      if (model && model.workspace) { inp.value = model.workspace.name; if (model.workspace.role) sel.value = model.workspace.role }
      const sv = f.appendChild(el("button", "shell-setting-act shell-setting-main", LABELS.save)); sv.type = "submit";
      f.addEventListener("submit", function (ev) {
        ev.preventDefault(); const v = String(inp.value || "").trim(); if (!v || !opts.write) return; sv.disabled = true;
        opts.write(workspaceOps(model && model.pins, v, sel.value)).then(function () {
          if (model) model.workspace = { name: v.slice(0, 80), role: sel.value }; sv.disabled = false; sv.textContent = LABELS.saved || LABELS.save; mark("name", true) },
          function () { sv.disabled = false; sv.textContent = LABELS.not_saved || LABELS.save });
      });
    }
    const cal = card("calendar", 2, LABELS.calendar, SAY.start_calendar);
    Promise.resolve(calendarRow(cal, function () { start(o) }, true)).then(function (on) { mark("calendar", on) });
    // 2. the viewer's own agent: the connector, then a question that proves it works; they say when it answered
    const ag = card("agent", 3, LABELS.your_agent, SAY.start_agent);
    if (typeof location !== "undefined" && /^https?:$/.test(location.protocol)) {
      copyRow(ag, LABELS.connector, location.origin + "/mcp", true);
      ag.appendChild(el("p", "shell-setting-sub", SAY.start_agent_how));
      copyRow(ag, LABELS.claude_code, "claude mcp add --transport http vexa " + location.origin + "/mcp", true);
      if (SAY.codex_line && LABELS.codex_cli) copyRow(ag, LABELS.codex_cli, SAY.codex_line.split("{mcp}").join(location.origin + "/mcp"), true);
      if (SAY.codex_app_how && LABELS.codex_app) howRow(ag, LABELS.codex_app, SAY.codex_app_how.split("{mcp}").join(location.origin + "/mcp"));
    }
    const chk = copyRow(ag, LABELS.check_it, SAY.check_agent);
    let agentOn = false; try { agentOn = localStorage.getItem("shell.start.agent") === "1" } catch (e) {}
    if (!agentOn) {
      const yes = chk.appendChild(el("button", "shell-setting-act", LABELS.it_works)); yes.type = "button";
      yes.addEventListener("click", function () { try { localStorage.setItem("shell.start.agent", "1") } catch (e) {} yes.remove(); mark("agent", true) });
    }
    // 3. a first call: the link sent from here (the first list's own command), then two things to ask the agent
    const fm = card("meeting", 4, LABELS.first_meeting, SAY.start_first);
    const cmd = o.command;
    if (cmd && typeof cmd.label === "string" && typeof cmd.ask === "string" && brain && typeof brain.ask === "function") {
      const row = fm.appendChild(el("form", "shell-start-send")), inp = row.appendChild(el("input", "shell-start-input"));
      inp.type = "url"; inp.required = true; if (typeof cmd.placeholder === "string") inp.setAttribute("placeholder", cmd.placeholder);
      const go = row.appendChild(el("button", "shell-setting-act shell-setting-main", cmd.label)); go.type = "submit";
      row.addEventListener("submit", function (ev) {
        ev.preventDefault(); const v = String(inp.value || "").trim(); if (!v) return;
        go.disabled = true; const args = {}; args[cmd.ask] = v;
        Promise.resolve(brain.ask("connection", { connection: cmd.connection, call: cmd.call, args: args })).then(function () {
          go.textContent = LABELS.sent; inp.value = "";
        }, function () { go.disabled = false; go.textContent = LABELS.not_moved || cmd.label });
      });
    }
    [SAY.try_tomorrow, SAY.try_prep].forEach(function (t) { copyRow(fm, null, t) });
    mark("name", !!(model && model.workspace)); mark("calendar", false); mark("agent", agentOn); mark("meeting", !!o.met);
    }
    if (use === "api" || use === "both") {   // the Developer steps: each done once its press was used, on this browser
      if (use === "both") page.appendChild(el("h2", "shell-start-group", LABELS.developer));
      const base = use === "both" ? 4 : 0;
      const doneDev = function (k) { try { localStorage.setItem("shell.start." + k, "1") } catch (e) {} mark(k, true) };
      DEV_STEPS.forEach(function (k, i) {
        const c = card(k, base + i + 1, SAY["w_" + k], SAY[k]); devStep(c, k, doneDev);
        let on = false; try { on = localStorage.getItem("shell.start." + k) === "1" } catch (e) {} mark(k, on);
      });
    }
    if (o.meetings && use !== "api") {
      const go = page.appendChild(el("a", "shell-setting-act shell-start-done", (LABELS.go_to || "") + " " + (o.label || ""))); go.setAttribute("href", o.meetings);
    }
    return Promise.resolve();
  }
  // the calendar's row (Settings and the set-up page): connected, with Disconnect, or a Connect press (the core's
  // connect:calendar, a top-level navigation to Google's consent and back)
  function calendarRow(box, again, bare) {   // bare: its card already says Calendar
    if (!brain || typeof brain.connections !== "function") return Promise.resolve(false);
    const cal = box.appendChild(el("div", "shell-setting"));
    const lab = cal.appendChild(el("div", "shell-setting-text"));
    if (!bare) lab.appendChild(el("span", "shell-setting-label", LABELS.calendar));
    const sub = lab.appendChild(el("div", "shell-setting-sub", ""));
    const act = cal.appendChild(el("span", ""));
    return Promise.resolve(brain.connections()).then(function (cs) {
      const mine = (cs || []).filter(function (c) { return c && /calendar/.test(String(c.provider)) && c.status !== "disconnected" && c.status !== "revoked" && c.status !== "awaiting_user" });
      if (mine.length) {
        sub.textContent = LABELS.connected;
        const d = act.appendChild(el("button", "shell-setting-act", LABELS.disconnect)); d.type = "button";
        d.addEventListener("click", function () {
          d.disabled = true;
          Promise.all(mine.map(function (c) { return brain.disconnect(c.id) })).then(again, function () { d.disabled = false });
        });
      } else {
        sub.textContent = LABELS.unconnected;
        const a = act.appendChild(el("a", "shell-setting-act", LABELS.connect)); a.setAttribute("href", "/api/connections/calendar/connect");
      }
      return mine.length > 0;
    }, function () { return false });
  }
  function settings(crumb) {
    if (stopPage) { stopPage(); stopPage = null }
    const mine = ++turn;
    if (!model) return ready.then(function () { if (mine === turn) return settingsNow(crumb) });   // its heading and packages are the model's
    return settingsNow(crumb);
  }
  // Settings' fold, wired by drawNav, moved into the page's closed group; a redraw of the sidebar brings the new one
  function placeFold(n) {
    const f = foldSlot && content.contains(foldSlot) && n.querySelector ? n.querySelector(".shell-settings-fold") : null; if (!f) return;
    const was = foldSlot.querySelector(".shell-settings-fold"); if (was) was.parentNode.removeChild(was);
    f.hidden = false; foldSlot.appendChild(f);
  }
  const ENFORCE_KEY = "write_rules_enforce";
  const ENFORCE_CLASSES = [["automation", "Automations"], ["task", "Agent tasks"], ["elevated", "Elevated sessions"], ["plain", "Plain sessions"],
                           ["open", "Open sessions"], ["connector", "Connectors"]];   // every class can be pressed: the core refuses a class whose lifts are missing (409)
  function enforceCard(page, card) {
    const slot = page.appendChild(el("div", "shell-enforce-slot"));
    // refused (403): one of the operator group whose step-up lapsed (it lasts 600 s, never renewed) sees the card locked, with a press that
    // signs in again; anyone else sees none. /v1/who only chooses the line: the setting's own door still decides every read and write
    function locked() {
      if (typeof brain.whoami !== "function" || typeof brain.who !== "function") return;
      Promise.resolve(brain.whoami()).then(function (w) {
        const me = w && typeof w.caller === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(w.caller) ? w.caller : null;
        return me ? brain.who(me) : null;
      }).then(function (who) {
        if (!who || who.in_operator_group !== true || !page.isConnected && typeof page.isConnected === "boolean") return;
        const c = card(LABELS.write_rules || "Write rules"); slot.appendChild(c); c.classList.add("shell-enforce-locked");
        c.appendChild(el("p", "shell-setting-sub shell-enforce-said", LABELS.sign_in_expired));
        ENFORCE_CLASSES.forEach(function (k) {
          const r = c.appendChild(el("div", "shell-setting"));
          r.appendChild(el("span", "shell-setting-label", k[1]));
          const b = r.appendChild(el("button", "shell-setting-act shell-enforce-press", LABELS.locked)); b.type = "button"; b.disabled = true;
        });
        const loc = typeof window !== "undefined" && window.location ? window.location : null;
        const back = loc ? encodeURIComponent(String(loc.pathname) + String(loc.search)).replace(/%2F/gi, "/") : "%2F";
        const go = c.appendChild(el("a", "shell-setting-act shell-enforce-step-up", LABELS.sign_in_again));
        go.setAttribute("href", "/api/auth/signin/google?elevate=1&callbackUrl=" + back);   // a top-level navigation: the provider asks again, then back here
      }, function () {});
    }
    (typeof brain.settingState === "function" ? brain.settingState(ENFORCE_KEY) : brain.setting(ENFORCE_KEY)).then(function (got) {
      if (got && got.forbidden === true) return locked();
      if (!got || !Array.isArray(got.value) || !page.isConnected && typeof page.isConnected === "boolean") return;
      let on = got.value.map(String);
      const c = card(LABELS.write_rules || "Write rules"); slot.appendChild(c);
      c.appendChild(el("p", "shell-setting-sub", LABELS.write_rules_sub || "Enforce the write rules for each kind of session. Off: the rules are checked and logged, not enforced."));
      const said = el("p", "shell-setting-sub shell-enforce-said"); said.setAttribute("role", "status");
      const rows = ENFORCE_CLASSES.map(function (k) {
        const r = c.appendChild(el("div", "shell-setting"));
        r.appendChild(el("span", "shell-setting-label", k[1]));
        // its state as the core holds it, “On” or “Off” alone, and a separate press beside it
        r.appendChild(el("span", "shell-setting-sub shell-enforce-state"));
        const b = r.appendChild(el("button", "shell-setting-act shell-enforce-press")); b.type = "button"; b.setAttribute("data-class", k[0]);
        return b;
      }).filter(Boolean);
      c.appendChild(said);
      function paint() { rows.forEach(function (b) { const is = on.indexOf(b.getAttribute("data-class")) >= 0; b.previousSibling.textContent = is ? LABELS.state_on : LABELS.state_off; b.textContent = is ? LABELS.turn_off : LABELS.turn_on }) }
      paint();
      rows.forEach(function (b) {
        b.addEventListener("click", function () {
          const k = b.getAttribute("data-class");
          rows.forEach(function (x) { x.disabled = true }); said.textContent = "";
          // the list as the core holds it now, one class changed: never a list kept from before
          brain.setting(ENFORCE_KEY).then(function (now) {
            if (!now || !Array.isArray(now.value)) throw new Error(LABELS.cant_read_setting || "Can\u2019t read the current setting");
            const cur = now.value.map(String), next = cur.indexOf(k) >= 0 ? cur.filter(function (x) { return x !== k }) : cur.concat([k]);
            return brain.setSetting(ENFORCE_KEY, next);
          }).then(function () { said.textContent = LABELS.saved || "Saved" }, function (err) {
            said.textContent = (LABELS.refused || "Refused") + (err && err.message ? ": " + String(err.message).slice(0, 200) : "");
          }).then(function () { return brain.setting(ENFORCE_KEY) }).then(function (now) {   // saved or refused, what the core holds now is drawn
            if (!now || !Array.isArray(now.value)) throw new Error("unread");
            on = now.value.map(String); rows.forEach(function (x) { x.disabled = false }); paint();
          }).catch(function () {   // unread: no state is drawn rather than one that may be wrong; the presses stay off until the page is read again
            rows.forEach(function (x) { x.previousSibling.textContent = ""; x.textContent = "" });
            said.textContent = (said.textContent ? said.textContent + " \u00b7 " : "") + (LABELS.cant_read_setting || "Can\u2019t read the current setting");
          });
        });
      });
    });
  }
  function settingsNow(crumb) {
    // the page going away gives up the group first: drawNav would move the new fold into it, and the fold would leave with it (a
    // second press on Settings, a calendar disconnected, a background read). Open stays open
    const wasOpen = !!(foldSlot && foldSlot.open && content.contains(foldSlot)); foldSlot = null;
    active = "Shell:settings"; drawNav();
    setCrumbs(crumb ? [crumb] : []);
    if (phone()) setOpen(false);
    clear();
    const page = content.appendChild(el("div", "shell-settings"));
    const own = model && model.entries.filter(function (e) { return e.pin === "fixed" && e.list === "settings" })[0];
    page.appendChild(el("h1", null, own ? own.label : null));   // the label the Shell's Entry declares
    // the viewer's own id: whoami's caller (its node carries no id), read once for this page; the Account id row and the self check use it
    let myId = viewer && viewer.id ? String(viewer.id) : "";
    const myIdP = myId ? Promise.resolve(myId) : Promise.resolve(brain && typeof brain.whoami === "function" ? brain.whoami() : null)
      .then(function (w) { myId = w ? String(callerOf(w) || "") : ""; return myId }, function () { return "" });
    // one card per part, its title on top, a row per setting (label left, its control right)
    function card(title) { const c = page.appendChild(el("section", "shell-set-card")); c.appendChild(el("h2", "shell-set-title", title)); return c }
    // who is signed in, and the press that ends this sign-in; only they see it
    if (viewer && (viewer.name || viewer.email)) {
      const acc = card(LABELS.account);
      [[LABELS.person_name, viewer.name], [LABELS.email, viewer.email]].forEach(function (x) {
        if (typeof x[1] !== "string" || !x[1].trim()) return;
        const r = acc.appendChild(el("div", "shell-setting"));
        r.appendChild(el("span", "shell-setting-label", x[0])); r.appendChild(el("span", "shell-setting-sub", x[1].trim()));
      });
      if (TSAY("acct_id")) {   // this account's id, with Copy: a test user is marked by it (no one else can read its address); shown once read
        const r = acc.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text")); r.hidden = true;
        tx.appendChild(el("span", "shell-setting-label", TSAY("acct_id"))); const code = tx.appendChild(el("div", "shell-setting-sub shell-setting-code"));
        const cp = r.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
        cp.addEventListener("click", function () { if (myId) compose.copyOrShow(doc, myId).then(function (ok) { if (ok) { cp.textContent = LABELS.copied; setTimeout(function () { cp.textContent = LABELS.copy }, 1500) } }) });
        myIdP.then(function (id) { if (!id) return; code.textContent = id; r.hidden = false });
      }
      if (opts.signOut) {
        const r = acc.appendChild(el("div", "shell-setting")); r.appendChild(el("span", "shell-setting-label", LABELS.this_browser));
        const b = r.appendChild(el("button", "shell-setting-act", LABELS.sign_out)); b.type = "button";
        b.addEventListener("click", function () { b.disabled = true; Promise.resolve(opts.signOut()).catch(function () { b.disabled = false }) });
      }
      // the viewer's own Delete (accountAsk): nothing shows until the core answers its route
      if (opts.accountDoor && typeof viewer.email === "string" && viewer.email.trim() && TSAY("acct_delete")) {
        const dl = acc.appendChild(el("div", "shell-setting shell-acct-delete")); dl.hidden = true;
        const when = function (t) { const d = Date.parse(t); return isFinite(d) ? new Date(d).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "" };
        const refresh = function () { return session.same().then(function (id) { return id ? accountAsk(opts.accountDoor, "delete").then(function (x) { return deleteStateOf(x, id) }) : null }).then(function (st) { if (live) drawDelete(st) }) };
        // one ask that changes the account: only as the viewer this page shows, else the card goes and nothing is sent
        const askAs = function (act) { return session.same().then(function (id) { const path = deletePath(act, id); if (path) return accountAsk(opts.accountDoor, path, null); if (live) drawDelete(null); return null }) };
        const win = doc.defaultView, recheck = function () {   // back in this tab: another account signed in meanwhile drops an open confirm
          if (!live || dl.isConnected === false) { win.removeEventListener("focus", recheck); doc.removeEventListener("visibilitychange", recheck); return }
          if (!doc.hidden) session.changed().then(function (yes) { if (yes && live) drawDelete(null) });
        };
        if (win && win.addEventListener && doc.addEventListener) { win.addEventListener("focus", recheck); doc.addEventListener("visibilitychange", recheck) }
        const drawDelete = function (st) {
          while (dl.firstChild) dl.removeChild(dl.firstChild);
          dl.hidden = !st; if (!st) return;
          const tx = dl.appendChild(el("div", "shell-setting-text")), said = el("div", "shell-setting-sub"); said.setAttribute("role", "status");
          const fail = function (x) { said.textContent = String(TSAY("acct_failed") || "{why}").split("{why}").join(accountWhy(x)) };
          if (st.state === "deleting") { tx.appendChild(el("span", "shell-setting-label", TSAY("acct_deleting"))); return }
          if (st.state === "pending") {
            tx.appendChild(el("span", "shell-setting-label", TSAY("acct_delete")));
            tx.appendChild(el("div", "shell-setting-sub", String(TSAY("acct_delete_due") || "{t}").split("{t}").join(when(st.due)))); tx.appendChild(said);
            const c = dl.appendChild(el("button", "shell-setting-act", TSAY("acct_delete_cancel"))); c.type = "button";
            c.addEventListener("click", function () {
              c.disabled = true; said.textContent = "";
              askAs("cancel").then(function (x) { if (!x) return; if (x.status === 200) return refresh(); c.disabled = false; fail(x) });
            });
            return;
          }
          tx.appendChild(el("span", "shell-setting-label", TSAY(st.test ? "acct_delete_test" : "acct_delete")));
          tx.appendChild(el("div", "shell-setting-sub", TSAY(st.test ? "acct_delete_test_how" : "acct_delete_how"))); tx.appendChild(said);
          const b = dl.appendChild(el("button", "shell-setting-act", TSAY(st.test ? "acct_delete_test" : "acct_delete"))); b.type = "button";
          b.addEventListener("click", function () {   // the confirm: their own email for a normal account; one more press for a test user
            b.hidden = true;
            const f = tx.appendChild(el("form", "shell-acct-confirm")); let inp = null;
            if (st.test) f.appendChild(el("span", "shell-setting-sub", TSAY("acct_delete_test_sure")));
            else { inp = f.appendChild(el("input", "shell-start-input")); inp.type = "email"; inp.autocomplete = "off"; inp.placeholder = TSAY("acct_delete_confirm") || ""; inp.setAttribute("aria-label", TSAY("acct_delete_confirm") || "") }
            const go = f.appendChild(el("button", "shell-setting-act", TSAY(st.test ? "acct_delete_yes" : "acct_delete"))); go.type = "submit";
            const no = f.appendChild(el("button", "shell-setting-act", TSAY("acct_not_now"))); no.type = "button";
            no.addEventListener("click", function () { drawDelete(st) });
            f.addEventListener("submit", function (ev) {
              ev.preventDefault(); if (go.disabled) return; said.textContent = "";
              if (inp && String(inp.value || "").trim().toLowerCase() !== String(viewer.email).trim().toLowerCase()) {   // say which address it takes, again on each press
                const w = String(TSAY("acct_delete_wrong") || "").split("{email}").join(String(viewer.email).trim());
                setTimeout(function () { said.textContent = w }, 150); inp.focus(); inp.select(); return;
              }
              go.disabled = true;
              askAs("start").then(function (x) {
                if (!x) return;
                if (x.status === 200 || x.status === 202) { if (st.test && opts.go) return opts.go("/"); return refresh() }   // a test user: signed out within seconds
                go.disabled = false; if (x.status === 400) said.textContent = String(TSAY("acct_delete_wrong") || "").split("{email}").join(String(viewer.email).trim()); else fail(x);
              });
            });
            if (inp) inp.focus();
          });
        };
        refresh();
      }
    }
    // the owner's own test users (the core's list), each with Delete: only outside a test user, only when there is one
    if (opts.testDoor && testKnown && !testId && TSAY("test_list") && brain && typeof brain.testAccounts === "function") {
      const tc = page.appendChild(el("section", "shell-set-card")); tc.hidden = true;
      tc.appendChild(el("h2", "shell-set-title", TSAY("test_list")));
      Promise.resolve(brain.testAccounts()).then(function (list) {
        if (!Array.isArray(list) || !list.length) return;
        list.forEach(function (a) {
          const r = tc.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text"));
          tx.appendChild(el("span", "shell-setting-label", String(TSAY("test_one") || "{n}").split("{n}").join(a.n || "")));
          const at = Date.parse(a.at); if (isFinite(at)) tx.appendChild(el("div", "shell-setting-sub", new Date(at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })));
          const say = tx.appendChild(el("div", "shell-setting-sub shell-test-said")); say.setAttribute("role", "alert");
          const b = r.appendChild(el("button", "shell-setting-act", TSAY("test_delete"))); b.type = "button";
          b.addEventListener("click", function () {
            b.disabled = true; say.textContent = "";
            testPress("drop", opts.testDoor, a.id).then(function (x) {
              if (x.go && !x.why) { r.parentNode.removeChild(r); if (!tc.querySelector(".shell-setting")) tc.hidden = true; return }
              b.disabled = false; say.textContent = failedLine(x.why);
            });
          });
        });
        tc.hidden = false;
      });
    }
    // the marker's test users: accounts marked here by their id (each one's Settings shows it); marked, an account's own Delete is done
    // within seconds. The card shows only when the core's delete route says this viewer is the marker; the mark is the marker's own
    // record, which the core trusts only when they wrote it
    if (opts.accountDoor && opts.write && brain && TSAY("test_mark_title")) {
      const mc = page.appendChild(el("section", "shell-set-card")); mc.hidden = true;
      mc.appendChild(el("h2", "shell-set-title", TSAY("test_mark_title")));
      mc.appendChild(el("p", "shell-setting-sub", TSAY("test_mark_how")));
      const ml = mc.appendChild(el("div", "shell-test-marks"));
      const mf = mc.appendChild(el("form", "shell-setting"));
      const mi = mf.appendChild(el("input", "shell-start-input")); mi.type = "text"; mi.autocomplete = "off"; mi.spellcheck = false;
      mi.placeholder = TSAY("test_mark_id") || ""; mi.setAttribute("aria-label", TSAY("test_mark_id") || "");
      const mb = mf.appendChild(el("button", "shell-setting-act", TSAY("test_mark_on"))); mb.type = "submit";
      const msaid = mc.appendChild(el("p", "shell-setting-sub")); msaid.setAttribute("role", "status");
      const mfail = function (e) { msaid.textContent = String(TSAY("acct_failed") || "{why}").split("{why}").join(String(e && e.message || e || "").slice(0, 200)) };
      let rec = null;
      const readFast = function () { return Promise.resolve(brain.v1("/nodes?key=" + FAST_KEY + "&of=me&facts_limit=1&links_limit=1")).then(fastOf, function () { return null }) };
      const save = function (change) {   // from what the record holds now, read again, so an edit never writes over a newer one
        return readFast().then(function (now) { if (!now) throw new Error("unread"); return opts.write(fastOps(now, change(now.ids))) }).then(loadMarks);
      };
      const drawMarks = function () {
        while (ml.firstChild) ml.removeChild(ml.firstChild);
        if (!rec.ids.length) ml.appendChild(el("p", "shell-setting-sub", TSAY("test_mark_none")));
        rec.ids.forEach(function (p) {
          const r = ml.appendChild(el("div", "shell-setting")), tx = r.appendChild(el("div", "shell-setting-text"));
          tx.appendChild(el("span", "shell-setting-label shell-setting-code", p));
          const u = r.appendChild(el("button", "shell-setting-act", TSAY("test_mark_off"))); u.type = "button";
          u.addEventListener("click", function () {
            u.disabled = true; msaid.textContent = "";
            save(function (all) { return all.filter(function (q) { return q !== p }) }).catch(function (e) { u.disabled = false; mfail(e) });
          });
        });
      };
      const loadMarks = function () { return readFast().then(function (x) { if (!live || !x) return; rec = x; drawMarks(); mc.hidden = false }) };
      mf.addEventListener("submit", function (ev) {
        ev.preventDefault(); const v = String(mi.value || "").trim().toLowerCase(); if (mb.disabled) return;
        if (!PERSON_ID.test(v)) { msaid.textContent = TSAY("test_mark_bad") || ""; return }
        if (myId && myId.toLowerCase() === v) { msaid.textContent = TSAY("test_mark_self") || ""; return }
        mb.disabled = true; msaid.textContent = "";
        save(function (all) { return all.indexOf(v) < 0 ? all.concat([v]) : all }).then(function () { mb.disabled = false; mi.value = "" }, function (e) { mb.disabled = false; mfail(e) });
      });
      session.same().then(function (id) { return id ? accountAsk(opts.accountDoor, "delete").then(function (x) { return deleteStateOf(x, id) }) : null }).then(function (st) { if (live && st && st.marker) loadMarks() });
    }
    if (!(model && model.frame && model.frame.brand)) {   // what the app was set up for here, and Change; never under a workspace's own brand, whose product is that one
      const uc = card((shellLabels().SENTENCES || {}).w_use_label), ur = uc.appendChild(el("div", "shell-setting"));
      ur.appendChild(el("span", "shell-setting-label", model && model.use === "both" ? LABELS.use_both : (shellLabels().SENTENCES || {})["w_use_" + (model && model.use || "workspace")]));
      const ua = ur.appendChild(el("a", "shell-setting-act", LABELS.use_change)); ua.setAttribute("href", "?p=use");
    }
    const look = card(LABELS.appearance);
    const row = look.appendChild(el("div", "shell-setting"));
    row.appendChild(el("span", "shell-setting-label", LABELS.theme)).id = "shell-theme-label";
    const group = row.appendChild(el("div", "shell-segmented"));
    group.setAttribute("role", "group"); group.setAttribute("aria-labelledby", "shell-theme-label");
    const buttons = THEMES.map(function (t) {
      const b = group.appendChild(el("button", null, LABELS[t]));
      b.type = "button"; b.setAttribute("data-theme", t); b.setAttribute("aria-pressed", t === theme ? "true" : "false");
      b.addEventListener("click", function () {
        if (t === theme) return;
        const before = theme;
        setTheme(t);
        buttons.forEach(function (x) { x.setAttribute("aria-pressed", x.getAttribute("data-theme") === t ? "true" : "false") });
        if (!opts.write) return;
        opts.write(themeOps(model && model.pins, t)).then(function (res) {
          const made = res && res.results && res.results[0];
          if (model && typeof model.pins !== "string" && made && made.id) model.pins = String(made.id);   // Pins made by this press
          if (model) model.theme = t;
        }, function () {                                                          // refused: back to what is stored
          setTheme(before);
          buttons.forEach(function (x) { x.setAttribute("aria-pressed", x.getAttribute("data-theme") === before ? "true" : "false") });
        });
      });
      return b;
    });
    // the name {brand} goes by for this person: what they typed, else the face's brand name as the box's hint; Save writes it on their
    // Pins, blank clears it. The calls the catalog's brand part names carry it from then on
    if (LABELS.brand_own) {
      const bc = card(LABELS.brand_own), bf = bc.appendChild(el("form", "shell-setting shell-brand-own"));
      bf.appendChild(el("span", "shell-setting-label", LABELS.brand_own_name)).id = "shell-brand-own-label";
      const inp = bf.appendChild(el("input", "shell-start-input")); inp.type = "text"; inp.maxLength = BRAND_NAME_MAX; inp.autocomplete = "off";
      inp.setAttribute("aria-labelledby", "shell-brand-own-label"); inp.value = brandOwn() || ""; inp.placeholder = brandFace() || LABELS.brand || "";
      const sv = bf.appendChild(el("button", "shell-setting-act", LABELS.save)); sv.type = "submit";
      const bsaid = bc.appendChild(el("p", "shell-setting-sub")); bsaid.setAttribute("role", "status");
      bf.addEventListener("submit", function (ev) {
        ev.preventDefault(); if (sv.disabled || !opts.write) return;
        const v = String(inp.value || "").trim().slice(0, BRAND_NAME_MAX); sv.disabled = true; bsaid.textContent = "";
        opts.write(brandNameOps(model && model.pins, v)).then(function (res) {
          const made = res && res.results && res.results[0];
          if (model && typeof model.pins !== "string" && made && made.id) model.pins = String(made.id);   // Pins made by this press
          if (model) { model.brand_own = v || null; model.brand_set = true } inp.value = v; bsaid.textContent = LABELS.saved || "";
          return brandSave(v || brandFace() || LABELS.brand);   // blank: the default this address shows goes to the meetings account
        }, function (err) { bsaid.textContent = (LABELS.refused || "") + (err && err.message ? ": " + String(err.message).slice(0, 200) : "") })
          .then(function () { sv.disabled = false });
      });
    }
    // the viewer's calendar: connected, with Disconnect, or a Connect press (the core's connect:calendar, a top-level navigation to
    // Google's consent and back)
    if (brain && typeof brain.connections === "function") calendarRow(card(LABELS.integrations), function () { settingsNow(crumb) });
    // the viewer's AI agent: this brain's MCP address, to add as a custom connector, and a copy press
    if (typeof location !== "undefined" && /^https?:$/.test(location.protocol)) {
      const ag = card(LABELS.your_agent).appendChild(el("div", "shell-setting"));
      const tx = ag.appendChild(el("div", "shell-setting-text"));
      tx.appendChild(el("span", "shell-setting-label", LABELS.connector));
      const url = location.origin + "/mcp";
      tx.appendChild(el("div", "shell-setting-sub shell-setting-code", url));
      const cp = ag.appendChild(el("button", "shell-setting-act", LABELS.copy)); cp.type = "button";
      cp.addEventListener("click", function () {
        const done = function () { cp.textContent = LABELS.copied; setTimeout(function () { cp.textContent = LABELS.copy }, 1500) };
        compose.copyOrShow(doc, url).then(function (ok) { if (ok) done() });
      });
    }
    // write rules: one switch per session class, the list read from the core first and sent whole with one class changed. Drawn only when
    // the core answers the read (the operator)
    if (brain && typeof brain.setting === "function" && typeof brain.setSetting === "function") enforceCard(page, card);
    if (nav && nav.querySelector && nav.querySelector(".shell-settings-fold")) {   // every page the sidebar does not list, Hidden and Edit sidebar: one closed group, last
      const g = page.appendChild(el("section", "shell-set-card shell-set-pages"));
      foldSlot = g.appendChild(el("details")); foldSlot.appendChild(el("summary", "shell-set-title", LABELS.all_pages));
      if (wasOpen) foldSlot.setAttribute("open", "");
      placeFold(nav);
    }
    return Promise.resolve();
  }

  function setCrumbs(list, subject, crumb) {   // crumb: a list page's own (its ref)
    pinFor = subject ? { id: String(subject) } : crumb ? listPinOf(crumb.pin) : null; drawPin();   // a record's own page, or a list's that names its pin
    drawRef(subject, crumb, list.length && list[list.length - 1].label);
    while (crumbs.firstChild) crumbs.removeChild(crumbs.firstChild);
    const lastC = list.length ? list[list.length - 1] : null;
    titleEl.textContent = lastC && lastC.label != null ? String(lastC.label) : "";
    list.forEach(function (c) {
      const li = crumbs.appendChild(el("li"));
      li.appendChild(el(c.href ? "a" : "span", null, c.label)).setAttribute(c.href ? "href" : "data-crumb", c.href || "");
    });
  }
  // a page swapped for the next one: what is on screen stays, dimmed a moment later, until the next is drawn; the bars come only when it
  // takes long (PENDING_MS) or nothing is on screen yet
  const PENDING_MS = 450;
  let staleBar = false;   // a new page asked for (wait) and its own path not set yet (show)
  let pendingT = null;
  function unpend() { if (pendingT) { clearTimeout(pendingT); pendingT = null } content.classList.remove("shell-pending"); content.removeAttribute("aria-busy") }
  function clear() {
    if (updateDialog) updateDialog.close();
    if (pageGraph) { pageGraph(); pageGraph = null }
    unpend();
    while (content.firstChild) content.removeChild(content.firstChild);
    // Shell pages without a composition use the record links in their content.
    if (graphB) pageGraph = connectGraph(graphB, content, null, null, "");
  }
  function bars() {
    clear(); if (staleBar) { staleBar = false; setCrumbs([]) }   // the bars stand for the next page: never under the last page's path and presses
    const sk = content.appendChild(el("div", "shell-skeleton"));
    sk.setAttribute("aria-busy", "true"); sk.setAttribute("aria-label", LABELS.loading);
    for (let i = 0; i < 7; i++) sk.appendChild(el("div", "shell-skel"));
  }
  function skeleton() {
    const shown = content.firstChild && !content.querySelector(":scope > .shell-skeleton, :scope > .shell-refused");
    if (!shown) { bars(); return }
    if (pendingT) clearTimeout(pendingT);
    content.classList.add("shell-pending"); content.setAttribute("aria-busy", "true");
    pendingT = setTimeout(function () { pendingT = null; bars() }, PENDING_MS);
  }
  function refused(codes) {
    clear();
    const r = content.appendChild(el("div", "shell-refused"));
    r.setAttribute("role", "status");
    codes.forEach(function (c) { r.appendChild(el("div", null, c)) });
  }

  // page: a composition.v1; crumb: {label, href} of the sidebar entry it opens under (the record's name is read off the page)
  // a page drawn again in its place stays as the viewer left it: the tab they pressed, what they unfolded
  function asLeft(was) {
    const all = function (n, q) { return n && n.querySelectorAll ? Array.prototype.slice.call(n.querySelectorAll(q)) : [] };
    const word = function (b) { const l = b.querySelector(".shell-tab-label"); return l ? l.textContent : "" };
    const tabs = all(was, ".shell-tabs-bar").map(function (bar) { const b = all(bar, '[role="tab"][aria-selected="true"]')[0]; return b ? word(b) : null });
    const folds = all(was, "details").map(function (d) { return d.open });
    return function (now) {
      const bars = all(now, ".shell-tabs-bar");
      if (bars.length === tabs.length) bars.forEach(function (bar, i) {
        const b = all(bar, '[role="tab"]').filter(function (x) { return word(x) === tabs[i] })[0];
        if (b && b.getAttribute("aria-selected") !== "true") b.click();
      });
      const ds = all(now, "details"); if (ds.length === folds.length) ds.forEach(function (d, i) { if (d.open !== folds[i]) d.open = folds[i] });
    };
  }
  // ── While someone types: nothing drawn takes it from them ────────────────────────────────────────────────────────────────
  // a field here holds what they typed (not a list's filters), they are in one, or a dialog is open
  const FIELDS = "input, textarea, select, [contenteditable]", wasIn = typeof WeakMap === "function" ? new WeakMap() : null;   // each field's value as they came to it
  function typedIn(f) {
    if (!wasIn || !wasIn.has(f) || /^(checkbox|radio)$/.test(String(f.type)) || wasIn.get(f) === f.value) return false;
    return !(f.closest && f.closest(".shell-filters")) && !(f.getClientRects && !f.getClientRects().length);
  }
  function onField(ev) { const f = ev.target; if (wasIn && f && f.matches && f.matches("input, textarea, select") && !typedIn(f)) wasIn.set(f, f.value) }
  if (wasIn) doc.addEventListener("focusin", onField);
  const fieldsIn = function (box) { return box && box.querySelectorAll ? Array.prototype.slice.call(box.querySelectorAll("input, textarea, select")) : [] };
  function typing(box) {
    // Defer quiet redraws until the current exploration is closed.
    if (doc.querySelector && doc.querySelector(".shell-panel, .shell-graph-dialog[open], .shell-update-dialog[open]")) return true;
    const a = doc.activeElement;
    if (a && box && box.contains && box.contains(a) && a.matches && a.matches(FIELDS) && !/^(checkbox|radio)$/.test(String(a.type))) return true;
    return fieldsIn(box).some(typedIn);
  }
  function untype(box) {   // they let go of what they typed here
    fieldsIn(box).forEach(function (f) { if (wasIn) wasIn.set(f, f.value) });
    const a = doc.activeElement; if (a && box.contains && box.contains(a) && a.blur) a.blur();
  }
  function whenDone(box, still) {   // once nobody types there; never, when it is no longer wanted
    return new Promise(function (ok) { (function look() { if (!still() || !typing(box)) return ok(); setTimeout(look, 500) })() });
  }
  // one drawing of a page: its own brain (host.js drawing), so what it writes is checked against what it showed. Quiet: it waits to
  // be drawn until nobody types where it goes. A change of its record calls changed, which draws it anew in its place
  function drawn(slot, page, subject, box, quiet, still, changed) {
    if (!brain || typeof brain !== "object") return compose.watch(doc, slot, page, opts.contract, brain, subject);
    const own = typeof brain.drawing === "function" ? brain.drawing(page) : Object.create(brain), ask = own.ask;
    let reading = true, queued = false;
    if (quiet && typeof ask === "function") own.ask = function (call, args) {
      const p = ask(call, args); return !reading || !p || !p.then ? p : p.then(function (v) { return whenDone(box, still).then(function () { return v }) });
    };
    own.shortcuts = recordShortcuts;
    own.newer = function (list) { return newer(list, box) };
    if (typeof brain.watch === "function") own.watch = function (call, args) {   // its several reads change at once: one drawing
      return brain.watch(call, args, function () {
        if (queued) return; queued = true;
        setTimeout(function () { whenDone(box, still).then(function () { queued = false; if (still()) changed() }) }, 0);
      });
    };
    return compose.watch(doc, slot, page, opts.contract, own, subject).then(function (stop) {
      reading = false;
      return quiet ? whenDone(box, still).then(function () { return stop }) : stop;
    });
  }
  // what they were saving changed meanwhile: the value there now, theirs, and which to keep. Nothing is written until they say;
  // closed, what they typed stays where it is. -> resolves to write theirs, rejects to leave it
  function newer(list, box) {
    return new Promise(function (ok, no) {
      const can = list.every(function (c) { return c.can }), title = (shellLabels().SENTENCES || {})[can ? "newer_title" : "newer_only"];
      const back = doc.activeElement, panel = doc.body.appendChild(el("div", "shell-panel shell-newer"));
      panel.setAttribute("role", "alertdialog"); panel.setAttribute("aria-modal", "true"); panel.setAttribute("aria-label", title);
      const bar = panel.appendChild(el("div", "shell-panel-bar")), x = bar.appendChild(el("button", "shell-more shell-panel-close", LABELS.close));
      const bx = panel.appendChild(el("div", "shell-create-box"));
      bx.style.margin = "16px"; bx.style.overflow = "auto";
      bx.appendChild(el("p", "shell-create-title", title));
      const say = function (head, v) {
        const f = bx.appendChild(el("div", "shell-create-field"));
        f.appendChild(el("span", "shell-create-label", head));
        const t = f.appendChild(el("div", null, v === undefined || v === null || v === "" ? MISSING : typeof v === "object" ? JSON.stringify(v) : String(v)));
        t.style.whiteSpace = "pre-wrap"; t.style.overflowWrap = "anywhere";
        if (/^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(String(v)) && typeof brain.byId === "function") brain.byId(String(v)).then(function (r) {   // a record: its name
          const b = r && bodyOf(r.body); if (b && (b.name || b.title)) t.textContent = String(b.name || b.title);
        }, function () {});
      };
      const texts = list.length > 1 ? list.filter(function (c) { return !/^\d+$/.test(String(c.mine)) }) : list;
      texts.forEach(function (c) {
        const f = list.length > 1 ? " · " + c.field.charAt(0).toUpperCase() + c.field.slice(1).replace(/_/g, " ") : "";
        say(LABELS.newer_now + f, c.now); say(LABELS.newer_yours + f, c.mine);
      });
      const row = bx.appendChild(el("div", "shell-edit-row"));
      const keep = row.appendChild(el("button", "shell-ref-move", LABELS.newer_keep)), save = can ? row.appendChild(el("button", "shell-ref-move shell-ref-move-main", LABELS.newer_mine)) : null;
      [x, keep, save].forEach(function (b) { if (b) b.type = "button" });
      const done = function (then) {
        if (!panel.parentNode) return;
        panel.parentNode.removeChild(panel); doc.removeEventListener("keydown", key, true); doc.removeEventListener("shell-leave", close);
        if (back && back.focus && back.isConnected) back.focus();
        then();
      };
      const close = function () { done(function () { no(new Error("newer")) }) };
      const key = function (e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close() }
        else if (e.key === "Tab") {   // it stays in the dialog
          const bs = [x, keep, save].filter(Boolean), i = bs.indexOf(doc.activeElement);
          e.preventDefault(); bs[(i + (e.shiftKey ? bs.length - 1 : 1) + (i < 0 && e.shiftKey ? 1 : 0)) % bs.length].focus();
        }
      };
      doc.addEventListener("keydown", key, true); doc.addEventListener("shell-leave", close);
      x.addEventListener("click", close);
      keep.addEventListener("click", function () { done(function () { untype(box); no(new Error("newer")); if (typeof opts.newer === "function") opts.newer() }) });
      if (save) save.addEventListener("click", function () { done(ok) });
      keep.focus();   // a stray Enter keeps what is there
    });
  }
  // quiet: the page already shown, read again: it stays until the new drawing takes its place (no bars)
  let autoGraph = true;
  function connectGraph(button, root, page, subject, name) {
    const rows = function () {
      if (subject) return [{ id: String(subject), title: name }];
      const tables = Array.from(root.querySelectorAll("table")).filter(t => brain.graphTables.has(t));
      if (tables.length) return tables.flatMap(t => brain.graphTables.get(t));
      const items = brain.graphRecords(page);
      if (items.length) return items;
      return Array.from(root.querySelectorAll('a[href*="o="]')).map(a => ({
        id: new URL(a.href).searchParams.get("o")
      })).filter(r => r.id && brain.href(r.id));
    };
    function inspect(body, id) {
      let disposed = false, turn = 0, stop;
      function refresh() {
        const mine = ++turn, still = () => !disposed && mine === turn;
        brain.graphRecord(id).then(function (comp) {
          if (!still()) return;
          const slot = el("div");
          return drawn(slot, comp, id, body, !!stop, still, refresh).then(function (end) {
            if (!still()) { end(); return }
            if (stop) stop();
            stop = end;
            body.replaceChildren(slot);
            compose.fit(slot);
          });
        }).catch(function () {
          if (still()) body.textContent = TSAY("more_failed");
        });
      }
      refresh();
      return () => { disposed = true; if (stop) stop() };
    }
    return shellActivity.pageGraph(button, root, brain, name, rows, !!subject, inspect);
  }
  let shownAs = null;   // the page last asked for, drawn again when its record changes
  function activity(menu, ownership, quiet) {
    if (quiet && active === "Shell:activity" && content.querySelector(".shell-activity")) return Promise.resolve();
    const page = { v: "composition.v1", reads: {}, page: { c: "frame", p: {
      title: LABELS.activity, lede: TSAY("activity_lede") }, kids: [] } };
    const crumb = { label: LABELS.activity, href: "?p=activity", active: "Shell:activity" };
    const pending = show(page, null, crumb), mine = turn;
    return pending.then(function () {
      if (!live || mine !== turn) return;
      const frame = content.querySelector(".shell-frame");
      if (!frame) return;
      frame.classList.add("shell-wide");
      const card = frame.querySelector(".shell-main").appendChild(el("div", "shell-table-view shell-list-card shell-activity"));
      const previous = stopPage;
      const dispose = shellActivity.mount(card, brain, menu, ownership, opts.recordHref);
      stopPage = function () { dispose(); if (previous) previous() };
    });
  }
  function show(page, subject, crumb, quiet, flashing) {
    if (quiet && pendingLayout && pendingLayout.busy) return Promise.resolve();
    if (!quiet) {
      pendingLayout = null;
      if (brain) brain.openTable = null;
    }
    if (quiet && !stopPage) quiet = false;   // nothing drawn to keep
    const mine = ++turn, still = function () { return live && mine === turn }, as = shownAs = [page, subject, crumb];
    if (stopPage && !quiet) { stopPage(); stopPage = null }
    if (crumb && crumb.active !== undefined) { active = crumb.active; drawNav() }
    if (!quiet) { staleBar = false; setCrumbs(crumb && crumb.label != null ? [crumb] : [], null, crumb); skeleton(); if (phone()) setOpen(false) }
    if (subject && doc.title && model && (model.entries || []).some(function (e) { return e.pin === "pinned" && String(e.id) === String(subject) && !e.label })
        && keepName(doc, String(subject), doc.title)) drawNav();   // a pinned page with no name: its title, once shown; no other page's
    const slot = el("div");
    const codes = compose.check(page, opts.contract);   // a refused page: its refusal codes, shown as data
    if (codes.length) { if (stopPage) { stopPage(); stopPage = null } refused(codes); return Promise.resolve() }
    return drawn(slot, page, subject, content, quiet, still, function () { if (shownAs === as) show(page, subject, crumb, true, true) }).then(function (stop) {
      if (!live || mine !== turn) { stop(); return }
      if (stopPage) stopPage();
      stopPage = stop;
      const f = slot.firstChild;
      if (!f) { refused([MISSING]); return }
      const left = quiet ? asLeft(content) : null, before = quiet && flashing ? compose.texts(content) : null;
      clear(); content.appendChild(slot);
      if (!quiet && doc.defaultView && doc.defaultView.scrollTo) try { doc.defaultView.scrollTo(0, 0) } catch (e) {}   // a new page opens at its top (the one before stayed on screen while it came)
      if (left) left(slot);
      compose.fit(slot);
      if (before) compose.flash(f, before);
      // the page's own title: the frame's head, else a record head a package draws (.shell-page-title): never “—” in the path
      const t = f.querySelector ? (f.querySelector(".shell-head > .shell-title, .shell-head > .shell-title-row > .shell-title") ||
        f.querySelector(".shell-head .shell-page-title, .shell-page-title, h1")) : null;
      // a list's page says its name in its title alone; a record's: where it is from, then it a record that lives in another (a page in
      // its space): the path goes through that one, under its own entry
      const upk = f.getAttribute ? f.getAttribute("data-up") : null;
      let path = crumb && crumb.label != null ? [crumb] : [];   // a crumb with no entry only carries its record's stale
      if (subject && upk) {
        const ue = opts.crumbFor ? opts.crumbFor(f.getAttribute("data-up-kind")) : null;
        if (ue && ue.active !== undefined) { active = ue.active; drawNav() }
        let ups = [{ key: upk, name: f.getAttribute("data-up-name") }];
        try { const all = JSON.parse(f.getAttribute("data-up-path") || "null"); if (Array.isArray(all) && all.length) ups = all } catch (e) {}   // a tree: each step up, the top first
        path = (ue ? [ue] : []).concat(ups.map(function (u) { return { label: u.name, href: opts.recordHref ? opts.recordHref(u.key) : null } }));
      }
      if (graphB) {
        if (pageGraph) pageGraph();
        pageGraph = connectGraph(graphB, slot, page, subject, t?.textContent || crumb?.label || doc.title);
        if (autoGraph && new URLSearchParams(doc.defaultView.location.search).get("layout") === "graph") graphB.click();
        autoGraph = false;
      }
      const words = shellLabels().SENTENCES || {};
      if (brain) brain.openTable = null;
      if (brain && crumb && (crumb.overview || crumb.layoutPage) && typeof shellOverview !== "undefined") {
        const previous = stopPage;
        const dispose = shellOverview.mount(f, crumb, brain, words, opts.recordHref, callerOf);
        if (crumb.overview === "home") restoreLayout(slot,crumb.overview,words,still).catch(()=>{});
        stopPage = function () { if (dispose) dispose(); if (previous) previous() };
      }
      if (brain && crumb && crumb.layoutPage) restoreLayout(slot, crumb.layoutPage, words, still).catch(() => {});
      if (subject && words.update_cloud && brain.whoami && !slot.querySelector(".shell-shortcuts")) {
        brain.whoami().then(who => showUpdates(slot, subject, words, who, still)).catch(() => {});
      }
      setCrumbs(!subject ? [] : path.concat([{ label: t ? t.textContent : null, href: opts.recordHref ? opts.recordHref(subject) : null }]), subject, crumb);
      const heading = slot.querySelector(".shell-head-names > .shell-page-title, .shell-head > .shell-title, .shell-title-row > .shell-title");
      if (heading && pinFor) heading.after(pinB);
      else top.insertBefore(pinB, spaceSlot);
    }, function (e) { if (live && mine === turn && !quiet) refused([e && (e.code || e.refusal || e.message) ? String(e.code || e.refusal || e.message) : MISSING]) });
  }
  function stop() {
    if (pageGraph) pageGraph();
    live = false; if (stopPage) stopPage();
    if (mq && mq.removeEventListener) mq.removeEventListener("change", onSystem);
    doc.removeEventListener("keydown", esc);
    if (wasIn) doc.removeEventListener("focusin", onField);
    if (doc.defaultView) doc.defaultView.removeEventListener("scroll", onScroll);
    if (app.parentNode) app.parentNode.removeChild(app);
  }
  // a record beside the list it was pressed in: its own page, narrow; the way to the full one, and Close
  let peeked = null, peekN = 0;
  function unpeek() {
    ++peekN;
    if (!peeked) return;
    if (peeked.graphStop) peeked.graphStop();
    if (peeked.stop) peeked.stop();
    doc.removeEventListener("keydown", peeked.esc);
    if (doc.defaultView) doc.defaultView.removeEventListener("resize", peeked.fit);
    if (peeked.el.parentNode) peeked.el.parentNode.removeChild(peeked.el);
    if (doc.body && doc.body.classList) doc.body.classList.remove("shell-peek-on");   // the page's own side drawer shows again
    if (peeked.was && doc.querySelector(".shell-dock-side:not(.shell-peek)")) doc.documentElement.style.setProperty("--shell-dock-r", peeked.was);   // the page's own drawer has its room back
    else doc.documentElement.style.removeProperty("--shell-dock-r");
    peeked = null;
  }
  // beside the list only where the list keeps PAGE_ROOM of its own; with less it lies over the list, which keeps its whole width
  function peekFit() {
    if (!peeked) return;
    if (peeked.sized && !peeked.dragging) peekWidth(peeked, peeked.sized, false);   // a narrower window: the kept width within its bounds again
    const w = peeked.el.offsetWidth, at = content.getBoundingClientRect ? content.getBoundingClientRect().left : 0;
    // a width the viewer chose sits beside the page while the page keeps PEEK_KEEP: the page reflows, never covered
    const over = ((doc.defaultView && doc.defaultView.innerWidth) || 0) - at - w < (peeked.sized || content.querySelector(".shell-activity") ? PEEK_KEEP : PAGE_ROOM);
    peeked.el.classList.toggle("shell-peek-over", over);
    if (over) { if (!peeked.was) doc.documentElement.style.removeProperty("--shell-dock-r") }
    else doc.documentElement.style.setProperty("--shell-dock-r", w + "px");
  }
  const PAGE_ROOM = 860;
  // its width, the viewer's: the grip on its left edge drags it, arrows move it, a double press gives it its own width back; kept in this
  // browser; none on a phone (it is the screen's)
  const PEEK_W = "shell.peek.width", PEEK_MIN = 360, PEEK_KEEP = 400, PEEK_STEP = 24;
  function peekMax() {
    const vw = (doc.defaultView && doc.defaultView.innerWidth) || 1024, at = content.getBoundingClientRect ? content.getBoundingClientRect().left : 0;
    return Math.max(PEEK_MIN, Math.min(Math.round(vw * 0.7), vw - at - PEEK_KEEP));
  }
  function peekKept() { try { const v = parseInt(doc.defaultView.localStorage.getItem(PEEK_W), 10); return v > 0 ? v : null } catch (e) { return null } }
  function peekWidth(p, w, keep) {   // w null: its own width again
    if (w == null) { p.sized = null; p.el.style.removeProperty("--shell-peek-w") }
    else { w = Math.round(Math.max(PEEK_MIN, Math.min(peekMax(), w))); p.el.style.setProperty("--shell-peek-w", w + "px"); if (keep !== false) p.sized = w }
    if (keep) try { const st = doc.defaultView.localStorage; if (w == null) st.removeItem(PEEK_W); else st.setItem(PEEK_W, String(w)) } catch (e) {}
    p.grip.setAttribute("aria-valuemin", String(PEEK_MIN)); p.grip.setAttribute("aria-valuemax", String(peekMax()));
    p.grip.setAttribute("aria-valuenow", String(p.el.offsetWidth || w || 0));
  }
  function peekGrip(p) {
    const g = p.grip = p.el.appendChild(el("div", "shell-dock-grip shell-peek-grip"));
    g.setAttribute("role", "separator"); g.setAttribute("aria-orientation", "vertical"); g.tabIndex = 0;
    g.setAttribute("aria-label", LABELS.peek_width); g.setAttribute("title", LABELS.peek_width);
    const set = function (w, keep) { peekWidth(p, w, keep); peekFit() };
    g.addEventListener("pointerdown", function (e) {
      if (e.button) return; e.preventDefault();
      const start = e.clientX, w0 = p.el.offsetWidth; p.dragging = true; p.el.classList.add("shell-dock-drag");
      if (g.setPointerCapture) try { g.setPointerCapture(e.pointerId) } catch (x) {}
      const move = function (m) { peekWidth(p, w0 + (start - m.clientX), false); peekFit() };
      const up = function () { g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up); g.removeEventListener("pointercancel", up);
        p.dragging = false; p.el.classList.remove("shell-dock-drag"); set(p.el.offsetWidth, true) };
      g.addEventListener("pointermove", move); g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
    });
    g.addEventListener("dblclick", function (e) { e.preventDefault(); set(null, true) });
    g.addEventListener("keydown", function (e) {
      const w = p.el.offsetWidth, step = e.shiftKey ? PEEK_STEP * 4 : PEEK_STEP;
      const to = e.key === "ArrowLeft" ? w + step : e.key === "ArrowRight" ? w - step : e.key === "Home" ? PEEK_MIN : e.key === "End" ? peekMax() : undefined;
      if (e.key === "Enter") { e.preventDefault(); set(null, true); return }
      if (to === undefined) return; e.preventDefault(); set(to, true);
    });
    const kept = peekKept(); if (kept) peekWidth(p, kept, false), p.sized = kept; else peekWidth(p, null, false);
  }
  function peek(page, subject, full, close, flashing) {
    const mine = ++peekN, still = function () { return live && mine === peekN };
    if (!peeked) {
      const p = peeked = { el: el("aside", "shell-dock shell-dock-side shell-peek"), stop: null, was: doc.documentElement.style.getPropertyValue ? doc.documentElement.style.getPropertyValue("--shell-dock-r") : "" };
      p.el.setAttribute("role", "complementary");
      const bar = p.el.appendChild(el("div", "shell-peek-bar"));
      // ONE side panel: a record opened while the page's own side drawer is open takes its place; a Back press, named as that drawer,
      // closes the record and the drawer is there again, as it was
      const own = doc.querySelector(".shell-dock-side:not(.shell-peek)");
      if (own) {
        const t0 = own.querySelector(".shell-drawer-head"), named = t0 ? String(t0.textContent || "").trim() : "";
        const bk = bar.appendChild(el("button", "shell-peek-back", named || LABELS.back)); bk.type = "button";
        bk.setAttribute("aria-label", LABELS.back + (named ? " " + named : "")); bk.setAttribute("title", LABELS.back);
        bk.addEventListener("click", function () { p.close() });
      }
      if (doc.body && doc.body.classList) doc.body.classList.add("shell-peek-on");
      if (graphB) p.graph = graphButton(bar);
      p.full = bar.appendChild(el("a", "shell-peek-full", LABELS.open_full));
      const x = bar.appendChild(el("button", "shell-dock-tool", "\u00d7")); x.type = "button";
      x.setAttribute("aria-label", LABELS.close); x.setAttribute("title", LABELS.close);
      x.addEventListener("click", function () { p.close() });
      p.body = p.el.appendChild(el("div", "shell-peek-body"));
      peekGrip(p);
      p.esc = function (e) { if (e.key !== "Escape" || e.defaultPrevented) return; const t = e.target; if (t && t.matches && t.matches("input, textarea, select, [contenteditable]")) return; p.close() };   // never while someone types
      doc.addEventListener("keydown", p.esc);
      doc.body.appendChild(p.el);
      p.fit = peekFit; peekFit();
      if (doc.defaultView) doc.defaultView.addEventListener("resize", p.fit);
    }
    const p = peeked;
    p.close = typeof close === "function" ? close : unpeek;   // it always closes
    p.full.setAttribute("href", full);
    if (p.graphStop) p.graphStop();
    if (p.graph && page && subject) p.graphStop = connectGraph(p.graph, p.body, page, subject, "");
    if (p.graph) p.graph.hidden = !page;
    if (!page || p.subject !== subject) {
      if (p.stop) { p.stop(); p.stop = null }
      while (p.body.firstChild) p.body.removeChild(p.body.firstChild);
      const sk = p.body.appendChild(el("div", "shell-skeleton")); sk.setAttribute("aria-busy", "true"); sk.setAttribute("aria-label", LABELS.loading);
      for (let i = 0; i < 5; i++) sk.appendChild(el("div", "shell-skel"));
      p.body.scrollTop = 0;
    }
    p.subject = subject;
    if (!page) return Promise.resolve();
    const slot = el("div");
    return drawn(slot, page, subject, p.body, !!p.stop, still, function () { if (peeked === p && p.subject === subject) peek(page, subject, full, close, true) }).then(function (stop) {
      if (mine !== peekN || peeked !== p) { stop(); return }
      const before = p.stop && flashing ? compose.texts(p.body) : null;
      const left = p.stop ? asLeft(p.body) : null;   // drawn again: as the viewer left it, and the first drawing's watch ends
      if (p.stop) p.stop();
      p.stop = stop;
      while (p.body.firstChild) p.body.removeChild(p.body.firstChild);
      p.body.appendChild(slot); if (left) left(slot); compose.fit(slot);
      if (before) compose.flash(slot, before);
    }, function () { if (mine === peekN && !p.stop) p.close() });
  }
  function menu2(m) { model = m; if (live) { setTheme(m.theme); drawNav(); drawPin(); carry(); if (onModel) onModel() } }
  // what a sign-in held alone goes over to the sign-ins group's Pins, once a load: then every sign-in has it
  let carried = false;
  // the core refusing it (403 not_allowed: an open sign-in may not write into the group's space) is final: it is said once and
  // that same carry is not sent again on each load; anything else is tried on the next load, as before
  const CARRY_NO = "vx-carry-refused";
  function carryStore() { try { return typeof localStorage === "object" && localStorage ? localStorage : null } catch (e) { return null } }
  function carry() {
    if (carried || !model || !model.carry || !opts.write) return;
    carried = true;
    const sig = JSON.stringify(model.carry), st = carryStore();
    if (st && st.getItem(CARRY_NO) === sig) return;
    Promise.resolve(opts.write(model.carry)).then(function () { return opts.pinned ? opts.pinned() : null }).catch(function (e) {
      if (!e || !e.refused) return;
      if (st) try { st.setItem(CARRY_NO, sig) } catch (x) {}
      if (typeof console !== "undefined") console.warn("shell sidebar: this sign-in's pins were not carried to the sign-ins group:", e.message);
    });
  }   // the sidebar, read again
  function wait() { ++turn; if (stopPage) { stopPage(); stopPage = null } staleBar = true; skeleton() }
  return { show: show, activity: activity, peek: peek, unpeek: unpeek, wait: wait, menu: menu2, settings: settings, start: start, onboard: onboard, use: use, dev: dev, selfhost: selfhost, setTheme: setTheme, stop: stop, ready: ready, el: app, brandArg: brandArg };
}

if (typeof window !== "undefined" && typeof module === "undefined") window.shellFrame = { mount: mount, partsIn: partsIn, packagesOn: packagesOn, packageSwitches: packageSwitches };

if (typeof module !== "undefined") {
  module.exports = { fastOf, fastOps, onboardOf, onboardJobId: toolResultId, onboardState, onboardOps, meName, partsIn, leadOf, hereHref, foldOf, PRIMS, mount, readSidebar, readInstalled, sidebar, drawSidebar, startOps, pinOps, listPinOf, opensOf, unpinOps, showOps, moveOps, switchOps,
                     themeOps, themeOf, applyTheme, THEMES, brandNameOps, brandNameOf, brandSavedOps, brandSavedOf, useOps, useOf, USES, workspaceOps, workspaceOf, ROLES,
                     bodyOf, nameOf, PINS_KEY, PIN_FACTS, IN, applyOrder, orderOf, joinPins, signInsGroup,
                     untitledOf, arrangeOps, resetOps, arrangement, rearranged, shifted, placedOf, entryKey, toggled, frameOf, topOn, slugOf, slugHints, faceFor, packagesOn, wsOf, packageSwitches, NOT_SLUG,
                     testUserOf, testUser, testPress, homeAddress, TEST_STEPS, accountAsk, deletePath, sessionGuard, deleteStateOf, accountWhy };
}
