/* node brain/packages/shell/tests/testuser_test.js · onboarding as a new user, over and over: the foot's “Try as a new
   user” runs the core's test door (POST /api/auth/test/new) and loads the tab's face or workspace address; while the tab is a test
   user (its own node's test-account fact, written by itself, source signin) a band at the top says so, with “Back to me” (back) and
   “Delete and start again” (back, delete?person=<it>, new: delete runs only from the owner's own session). A refusal is said in
   place; one after the tab went back to its owner is said on the next load. The door is a mock fetch here: nothing is made */
const CW = require("./compiled.js");
const { mount, testUserOf, testUser, testPress, homeAddress, TEST_STEPS } = require("../ui/sidebar.js");
const S = CW.WORDS.sentences, J = JSON.stringify;

let failed = 0;
function check(name, ok, why) { console.log((ok ? "ok   " : "FAIL ") + name + (ok ? "" : " " + JSON.stringify(why))); if (!ok) failed++; }

const ME = "11111111-1111-4111-8111-111111111111", OWNER = "22222222-2222-4222-8222-222222222222";
const MARK = { body: { kind: "test-account", test: true, owner: OWNER, n: "a1b2" }, by: ME, source: "signin" };
const kept = {};
global.sessionStorage = { getItem: (k) => (k in kept ? kept[k] : null), setItem: (k, v) => { kept[k] = String(v) }, removeItem: (k) => { delete kept[k] } };
const clear = () => Object.keys(kept).forEach((k) => delete kept[k]);
// the door as a mock: each answer by path, in turn; every call kept as “METHOD path credentials”
function door(answers) {
  const calls = [];
  const f = function (path, init) {
    calls.push((init && init.method) + " " + path + " " + (init && init.credentials));
    const a = answers[path.split("?")[0].replace("/api/auth/test/", "")];
    if (a === "offline") return Promise.reject(new Error("offline"));
    const [status, body] = a || [404, { error: "no such path" }];
    return Promise.resolve({ status: status, ok: status < 300, json: () => Promise.resolve(body) });
  };
  f.calls = calls;
  return f;
}

(async function () {
  // ── which session is a test user: its own node's mark, nothing else ──────────────────────────────────────────────────────
  check("the mark it wrote on itself (test-account, test, owner, n; by itself, source signin): a test user", testUserOf(ME, [MARK]) === ME);
  const not = [Object.assign({}, MARK, { by: OWNER }), Object.assign({}, MARK, { source: "core" }), { body: Object.assign({}, MARK.body, { test: false }), by: ME, source: "signin" },
    { body: Object.assign({}, MARK.body, { owner: ME }), by: ME, source: "signin" }, { body: { kind: "test-account", test: true, owner: OWNER }, by: ME, source: "signin" },
    { body: { kind: "test-account-entered", by: OWNER }, by: OWNER, source: "signin" }];
  check("a mark written by another (its owner too), another source, test false, its own owner, no n, or another kind: not a test user",
        not.every((f) => testUserOf(ME, [f]) === null) && testUserOf(ME, []) === null && testUserOf(null, [MARK]) === null, not.map((f) => testUserOf(ME, [f])));
  const asked = [];
  const brainOf = (facts) => ({ whoami: async () => ({ caller: ME, groups: [] }), factsOf: async (ids, kinds, lim) => { asked.push(J([ids, kinds, lim])); return facts } });
  check("testUser reads the signed-in user's own node for that one kind (factsOf: ids, kinds, lim)", await testUser(brainOf([MARK])) === ME
        && asked.join() === J([[ME], ["test-account"], 5]), asked);

  // the host's own brain (host.js makeBrain), its reads a mock fetch: a mark as the core writes it reaches testUser through it;
  // a key named twice in that object would hide the first
  const src = require("fs").readFileSync(require("path").join(__dirname, "../ui/host.js"), "utf8");
  const lit = src.slice(src.indexOf("  function makeBrain("), src.indexOf("\n  function ", src.indexOf("  function makeBrain(") + 10));
  const keys = (lit.match(/^      [A-Za-z_$][\w$]*(?=: )/gm) || []).map((k) => k.trim()), twice = keys.filter((k, i) => keys.indexOf(k) !== i);
  check("host.js's brain object names each key once", keys.length > 40 && keys.indexOf("factsOf") >= 0 && twice.length === 0, twice);
  const host = require("../ui/host.js"), reads = [];
  const coreNode = (facts) => ({ id: ME, rev: 1, by: ME, body: { kind: "Person", name: "Test" }, facts: facts, links: [] });
  const realBrain = (facts) => host.makeBrain(function (path) {
    reads.push(path);
    const body = /^\/v1\/whoami/.test(path) ? { caller: ME, groups: [] } : /^\/v1\/nodes\?/.test(path) ? { nodes: [coreNode(facts)] } : null;
    return Promise.resolve({ status: body ? 200 : 404, ok: !!body, json: () => Promise.resolve(body), text: () => Promise.resolve(J(body)) });
  }, function () {}, null, null);
  const coreMark = { at: "2026-12-19T18:00:00Z", by: ME, source: "signin", body: J({ n: "a1b2", kind: "test-account", test: true, owner: OWNER }) };
  check("the host's brain: a mark as the core writes it (n, kind, test, owner; by itself, source signin): a test user",
        await testUser(realBrain([coreMark])) === ME, reads);
  const read = reads.filter((r) => /\/v1\/nodes\?/.test(r))[0] || "";
  check("…read as one /v1/nodes for its own id and that one kind", read.indexOf("ids=" + ME) >= 0 && read.indexOf("fact_kinds=test-account") >= 0, read);
  const listBrain = (status, body) => host.makeBrain(function (path) { reads.push(path);
    if (/^\/v1\/whoami/.test(path)) return Promise.resolve({ status: 200, ok: true, json: () => Promise.resolve({ caller: ME }) });
    return Promise.resolve({ status: status, ok: status < 300, json: () => Promise.resolve(body), text: () => Promise.resolve(J(body)) }) }, function () {}, null, null);
  const T9 = "55555555-5555-4555-8555-555555555555";
  let tl = await listBrain(200, { accounts: [{ person: T9.toUpperCase(), n: "a1b2", at: "2026-12-19T18:00:00Z" }, { person: "nope", n: "x" }] }).testAccounts();
  check("the host's brain: the owner's own test users from GET /v1/test-accounts, as {id, n, at}; an entry with no id left out",
        J(tl) === J([{ id: T9, n: "a1b2", at: "2026-12-19T18:00:00Z" }]) && reads.slice(-3).map((r) => r.split("?")[0]).join() === "/v1/whoami,/v1/test-accounts,/v1/whoami", [tl, reads.slice(-4)]);
  tl = await listBrain(403, { error: "test accounts are made from your own sign-in" }).testAccounts();
  check("…refused (inside a test user): none", J(tl) === "[]", tl);
  check("the host's brain: no mark, or one by another: not a test user", await testUser(realBrain([])) === null
        && await testUser(realBrain([Object.assign({}, coreMark, { by: OWNER })])) === null);
  check("testUser: no mark, no read to make it, or a failed read: not a test user", await testUser(brainOf([])) === null && await testUser({}) === null
        && await testUser({ whoami: async () => { throw new Error("x") }, factsOf: async () => [MARK] }) === null);

  // ── where a press lands: the tab's face or workspace, by the slug the tab keeps; the engine names none ────────────────────
  clear(); check("no slug kept: the root", homeAddress() === "/");
  kept["shell:ws"] = "demo"; check("the tab's face or workspace: /<its slug>", homeAddress() === "/demo");
  kept["shell:ws"] = "v1"; check("a reserved name kept is no slug: the root", homeAddress() === "/");
  kept["shell:ws"] = "demo";

  // ── the presses: the door's steps in order, POST from this site with its cookie ─────────────────────────────────────────
  check("the steps: try is new; back is back; again is back, delete, new; stop is back, delete; drop is delete",
        JSON.stringify(TEST_STEPS) === '{"try":["new"],"back":["back"],"again":["back","delete","new"],"stop":["back","delete"],"drop":["delete"]}');
  let d = door({ new: [201, { person: "t1", url: "x" }] }), r = await testPress("try", d);
  check("Try as a new user: one POST to test/new with the tab's pick as its landing, same-origin; on 201 the tab's address", JSON.stringify(d.calls) === '["POST /api/auth/test/new?landing=demo same-origin"]' && r.go === "/demo" && !r.why, [d.calls, r]);
  clear(); d = door({ new: [201, {}] }); r = await testPress("try", d);
  check("no pick kept: test/new with no query, the root", JSON.stringify(d.calls) === '["POST /api/auth/test/new same-origin"]' && r.go === "/", [d.calls, r]);
  kept["shell:ws"] = "v1"; d = door({ new: [201, {}] }); r = await testPress("try", d);
  check("a kept name that is no name (reserved): no landing", JSON.stringify(d.calls) === '["POST /api/auth/test/new same-origin"]', d.calls);
  kept["shell:ws"] = " Test-Partner "; d = door({ new: [201, {}] }); r = await testPress("try", d);
  check("the landing is the pick as read (trimmed, lower case), spelled for a query", JSON.stringify(d.calls) === '["POST /api/auth/test/new?landing=test-partner same-origin"]', d.calls);
  kept["shell:ws"] = "demo";
  d = door({ new: [429, { error: "too many test accounts made this minute" }] }); r = await testPress("try", d);
  check("refused (429): its own words, and nothing is loaded", !r.go && r.why === "too many test accounts made this minute", r);
  d = door({ new: [500, {}] }); r = await testPress("try", d);
  check("refused with no words: its status", !r.go && r.why === "500", r);
  d = door({ new: "offline" }); r = await testPress("try", d);
  check("no answer at all: offline", !r.go && r.why === "offline", r);
  d = door({ back: [200, { person: OWNER }] }); r = await testPress("back", d, ME);
  check("Back to me: one POST to test/back; on 200 the tab's address", JSON.stringify(d.calls) === '["POST /api/auth/test/back same-origin"]' && r.go === "/demo" && !r.why, [d.calls, r]);
  d = door({ back: [200, { person: "99999999-9999-4999-8999-999999999999" }], delete: [200, {}], new: [201, {}] }); r = await testPress("again", d, ME, OWNER);
  check("again: the door says it went back to someone else: nothing after it, and why", d.calls.length === 1 && r.go && r.why === "the session changed", [d.calls, r]);
  d = door({ back: [200, { person: OWNER.toUpperCase() }], delete: [200, {}] }); r = await testPress("stop", d, ME, OWNER);
  check("stop: back to the owner it names: the delete goes on", d.calls.length === 2 && r.go && !r.why, [d.calls, r]);
  d = door({ back: [401, { error: "no owner session to go back to: sign in again" }] }); r = await testPress("back", d, ME);
  check("Back to me with no owner left (401: the door signed the tab out): loaded, so the tab asks to sign in", r.go === "/demo" && !r.why, r);
  d = door({ back: [200, {}], delete: [200, { deleted: true }], new: [201, {}] }); r = await testPress("again", d, ME);
  check("Delete and start again: back, then delete that test user, then new, in that order", JSON.stringify(d.calls) === JSON.stringify(["POST /api/auth/test/back same-origin",
        "POST /api/auth/test/delete?person=" + ME + " same-origin", "POST /api/auth/test/new?landing=demo same-origin"]) && r.go === "/demo" && !r.why, [d.calls, r]);
  d = door({ back: [200, {}], delete: [404, { error: "no test account of yours with this id" }], new: [201, {}] }); r = await testPress("again", d, ME);
  check("one already gone (404): a new one all the same", d.calls.length === 3 && r.go === "/demo" && !r.why, [d.calls, r]);
  d = door({ back: [500, { error: "busy" }], delete: [200, {}], new: [201, {}] }); r = await testPress("again", d, ME);
  check("back refused: nothing deleted, nothing made, nothing loaded", d.calls.length === 1 && !r.go && r.why === "busy", [d.calls, r]);
  d = door({ back: [200, {}], delete: [200, {}], new: [429, { error: "too many test accounts made this minute" }] }); r = await testPress("again", d, ME);
  check("new refused after back: the owner's own tab is loaded, and why goes with it", d.calls.length === 3 && r.go === "/demo" && r.why === "too many test accounts made this minute", [d.calls, r]);
  d = door({ back: [200, {}], delete: [503, { error: "the test account could not be deleted" }], new: [201, {}] }); r = await testPress("again", d, ME);
  check("delete refused after back: no new one, the owner's tab loaded, and why", d.calls.length === 2 && r.go === "/demo" && r.why === "the test account could not be deleted", [d.calls, r]);

  d = door({ back: [200, {}], delete: [200, { deleted: true }] }); r = await testPress("stop", d, ME);
  check("Delete and stop: back, then delete that test user, then the tab's address; no new one", JSON.stringify(d.calls) === JSON.stringify(["POST /api/auth/test/back same-origin",
        "POST /api/auth/test/delete?person=" + ME + " same-origin"]) && r.go === "/demo" && !r.why, [d.calls, r]);
  d = door({ back: [500, { error: "busy" }], delete: [200, {}] }); r = await testPress("stop", d, ME);
  check("Delete and stop, back refused: nothing deleted, nothing loaded", d.calls.length === 1 && !r.go && r.why === "busy", [d.calls, r]);
  d = door({ back: [200, {}], delete: [503, { error: "the test account could not be deleted" }] }); r = await testPress("stop", d, ME);
  check("Delete and stop, delete refused after back: the owner's tab loaded, and why", d.calls.length === 2 && r.go === "/demo" && r.why === "the test account could not be deleted", [d.calls, r]);
  d = door({ back: [200, {}], delete: [404, {}] }); r = await testPress("stop", d, ME);
  check("Delete and stop, already gone (404): loaded, no why", r.go === "/demo" && !r.why, r);
  const T2 = "33333333-3333-4333-8333-333333333333";
  d = door({ delete: [200, { deleted: true }] }); r = await testPress("drop", d, T2);
  check("drop (Settings): one POST to delete that one, from the owner's own sign-in; no back, no new", JSON.stringify(d.calls) === JSON.stringify(["POST /api/auth/test/delete?person=" + T2 + " same-origin"]) && r.go && !r.why, [d.calls, r]);
  d = door({ delete: [403, { error: "only from your own sign-in" }] }); r = await testPress("drop", d, T2);
  check("drop refused: its words, nothing to load", !r.go && r.why === "only from your own sign-in", r);

  // ── drawn: the band only in a test session; the foot's press only outside one ───────────────────────────────────────────
  const plain = await drawn({ brain: brainOf([]) });
  check("not a test user: no band, the root unmarked, “Try as a new user” in the foot beside the account",
        !plain.band && !plain.marked && !plain.tryPress && plain.viewer === "Ana Example", plain.summary);
  const test = await drawn({ brain: brainOf([MARK]) });
  check("a test user: the band at the top, “Test user · Back to me · Delete and stop · Delete and start again”, the root marked for its height",
        test.band && test.app.childNodes[0] === test.band && test.bandText === [S.test_user, "\u00b7", S.test_back, "\u00b7", S.test_stop, "\u00b7", S.test_again].join("") && test.marked, test.bandText);
  check("a test user: no “Try as a new user” (the door makes none from a test user); the account still named", !test.tryPress && test.viewer === "Ana Example", test.summary);
  const bare = await drawn({ brain: brainOf([MARK]), noDoor: true });
  check("no door given: neither the band nor the press", !bare.band && !bare.tryPress && !bare.marked, bare.summary);

  // ── pressed: each press runs its steps and loads where it lands; a refusal is said in place ─────────────────────────────
  S.test_try = "Try as a new user";   // a press drawn only where the words name it (the Shell's own do no longer)
  let p = await drawn({ brain: brainOf([]), answers: { new: [201, {}] } });
  await p.press(p.tryPress);
  check("pressing Try: test/new, then the tab's address loaded", p.door.calls.join() === "POST /api/auth/test/new?landing=demo same-origin" && p.went.join() === "/demo", [p.door.calls, p.went]);
  p = await drawn({ brain: brainOf([]), answers: { new: [429, { error: "too many test accounts made this minute" }] } });
  await p.press(p.tryPress);
  const said = p.find((x) => x.cls.has("shell-test-said"))[0];
  check("pressing Try, refused: said in place (role alert), nothing loaded, the press usable again", said && said.textContent === S.test_failed.replace("{why}", "too many test accounts made this minute")
        && said.getAttribute("role") === "alert" && !p.went.length && p.find((x) => x.cls.has("shell-test-try"))[0].disabled !== true, [said && said.textContent, p.went]);
  delete S.test_try;
  p = await drawn({ brain: brainOf([MARK]), answers: { back: [200, {}] } });
  await p.press(p.bandPress(S.test_back));
  check("pressing Back to me: test/back, then the tab's address", p.door.calls.join() === "POST /api/auth/test/back same-origin" && p.went.join() === "/demo", [p.door.calls, p.went]);
  p = await drawn({ brain: brainOf([MARK]), answers: { back: [200, {}], delete: [200, {}], new: [201, {}] } });
  await p.press(p.bandPress(S.test_again));
  check("pressing Delete and start again: back, delete this test user, new, then the address", p.door.calls.map((c) => c.split(" ")[1]).join() === "/api/auth/test/back,/api/auth/test/delete?person=" + ME + ",/api/auth/test/new?landing=demo"
        && p.went.join() === "/demo", [p.door.calls, p.went]);
  p = await drawn({ brain: brainOf([MARK]), answers: { back: [200, {}], delete: [200, {}] } });
  await p.press(p.bandPress(S.test_stop));
  check("pressing Delete and stop: back, delete this test user, then the address; no new one", p.door.calls.map((c) => c.split(" ")[1]).join() === "/api/auth/test/back,/api/auth/test/delete?person=" + ME
        && p.went.join() === "/demo", [p.door.calls, p.went]);
  p = await drawn({ brain: brainOf([MARK]), answers: { back: [500, { error: "busy" }] } });
  await p.press(p.bandPress(S.test_back));
  const note = p.find((x) => x.cls.has("shell-test-band-note"))[0];
  check("a band press refused before back: said in the band, nothing loaded", note && note.textContent === S.test_failed.replace("{why}", "busy") && !p.went.length, note && note.textContent);
  p = await drawn({ brain: brainOf([MARK]), answers: { back: [200, {}], delete: [200, {}], new: [429, { error: "too many test accounts made this minute" }] } });
  await p.press(p.bandPress(S.test_again));
  check("refused after back: the owner's address loaded, why kept for the next load", p.went.join() === "/demo" && kept["shell:test-said"] === S.test_failed.replace("{why}", "too many test accounts made this minute"), kept);
  const next = await drawn({ brain: brainOf([]) });
  const once = next.find((x) => x.cls.has("shell-test-said"))[0];
  check("the next load says it once in the foot, and keeps it no longer", once && once.textContent === S.test_failed.replace("{why}", "too many test accounts made this minute") && !("shell:test-said" in kept), once && once.textContent);

  // ── Settings: your own test users, each with Delete; only outside a test user, only when there is one ────────────────────
  const T3 = "44444444-4444-4444-8444-444444444444", listed = [{ id: T2, n: "a1b2", at: "2026-12-19T18:00:00Z" }, { id: T3, n: "c3d4", at: "2026-12-19T19:00:00Z" }];
  const withList = (facts, list) => Object.assign(brainOf(facts), { testAccounts: async () => list });
  let st = await drawn({ brain: withList([], listed), answers: { delete: [200, { deleted: true }] } });
  st.frame.settings(); await st.settle();
  const card = () => st.find((x) => x.cls.has("shell-set-card") && x.childNodes[0] && x.childNodes[0].textContent === S.test_list)[0];
  const rowsOf = () => card() ? card().childNodes.filter((x) => x.cls.has("shell-setting")) : [];
  check("Settings: “Your test users”, a row each, its short code, with Delete", card() && !card().hidden && rowsOf().length === 2
        && rowsOf()[0].textContent.indexOf(S.test_one.replace("{n}", "a1b2")) === 0 && rowsOf()[0].childNodes[1].textContent === S.test_delete, card() && card().textContent);
  await st.press(rowsOf()[1].childNodes[1]);
  check("Delete: one POST to delete that one, nothing loaded, its row gone", st.door.calls.join() === "POST /api/auth/test/delete?person=" + T3 + " same-origin" && !st.went.length && rowsOf().length === 1, [st.door.calls, st.went]);
  await st.press(rowsOf()[0].childNodes[1]);
  check("the last one deleted: the card hides", card() && card().hidden === true && rowsOf().length === 0, card() && card().hidden);
  st = await drawn({ brain: withList([], listed), answers: { delete: [403, { error: "only from your own sign-in" }] } });
  st.frame.settings(); await st.settle();
  await st.press(rowsOf()[0].childNodes[1]);
  check("Delete refused: said under its row, the row kept, the press usable again", rowsOf().length === 2 && rowsOf()[0].textContent.indexOf(S.test_failed.replace("{why}", "only from your own sign-in")) >= 0
        && rowsOf()[0].childNodes[1].disabled === false, rowsOf()[0] && rowsOf()[0].textContent);
  st = await drawn({ brain: withList([], []) }); st.frame.settings(); await st.settle();
  check("none of their own: no card", !card() || card().hidden === true);
  st = await drawn({ brain: withList([MARK], listed) }); st.frame.settings(); await st.settle();
  check("inside a test user: no card", !card());
  st = await drawn({ brain: withList([], listed), noDoor: true }); st.frame.settings(); await st.settle();
  check("no door given: no card", !card());

  console.log(failed ? failed + " failed" : "testuser all passed"); process.exitCode = failed ? 1 : 0;
})().catch(function (e) { console.error(e); process.exitCode = 1 });

// the frame as mount draws it, over a small DOM of its own; the door a mock, and where it went kept
async function drawn(o) {
  function El(tag) {
    const e = { tagName: String(tag).toUpperCase(), childNodes: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, style: {}, hidden: false, dataset: {},
      get children() { return this.childNodes }, get firstChild() { return this.childNodes[0] || null },
      get nextSibling() { const p = this.parentNode; return p ? p.childNodes[p.childNodes.indexOf(this) + 1] || null : null },
      get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
      get classList() { const s = this; return { add: (...c) => c.forEach((x) => s.cls.add(x)), remove: (...c) => c.forEach((x) => s.cls.delete(x)),
        toggle: (c, on) => { if (on === undefined ? !s.cls.has(c) : on) s.cls.add(c); else s.cls.delete(c) }, contains: (c) => s.cls.has(c) } },
      _text: "", get textContent() { return this._text + this.childNodes.map((k) => k.textContent).join("") }, set textContent(v) { this._text = String(v); this.childNodes = [] },
      setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
      appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c },
      insertBefore(c, r) { if (!r) return this.appendChild(c); if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.splice(this.childNodes.indexOf(r), 0, c); return c },
      replaceChild(c, old) { this.insertBefore(c, old); this.removeChild(old); return old },
      removeChild(c) { this.childNodes = this.childNodes.filter((x) => x !== c); c.parentNode = null; return c }, remove() { if (this.parentNode) this.parentNode.removeChild(this) },
      addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, querySelector() { return null }, querySelectorAll() { return [] },
      closest() { return null }, matches() { return false }, focus() {}, contains() { return false }, getBoundingClientRect() { return { width: 0, height: 0, top: 0, left: 0 } } };
    return e;
  }
  const win = { matchMedia: () => ({ matches: false, addEventListener() {} }), localStorage: { getItem: () => null, setItem() {} }, addEventListener() {}, removeEventListener() {}, scrollTo() {},
    requestAnimationFrame: () => 0, getComputedStyle: () => ({}) };
  const html = El("html"), body = El("body"), doc = { body, documentElement: html, defaultView: win, title: "", createElement: El, createElementNS: (ns, t) => El(t),
    createTextNode: (t) => { const n = El("#text"); n._text = String(t); return n }, addEventListener() {}, removeEventListener() {},
    querySelector: () => null, querySelectorAll: () => [], get activeElement() { return null } };
  const root = El("div"), went = [], d = door(o.answers || {});
  const opts = { brain: o.brain, contract: {}, model: { entries: [], pins: null }, viewer: { id: ME, name: "Ana Example" }, words: CW.WORDS, icons: CW.ICONS, write: () => Promise.resolve() };
  if (!o.noDoor) { opts.testDoor = d; opts.go = (to) => { went.push(to) } }
  const frame = mount(doc, root, opts);
  const settle = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)) };
  await settle();
  const find = (f, n, out = []) => { n = n || root; if (f(n)) out.push(n); n.childNodes.forEach((k) => find(f, k, out)); return out };
  const app = find((x) => x.cls.has("shell-app"))[0], band = find((x) => x.cls.has("shell-test-band"))[0] || null;
  const tryPress = find((x) => x.cls.has("shell-test-try"))[0] || null, viewer = find((x) => x.cls.has("shell-viewer"))[0];
  return { app, band, tryPress, door: d, went, find, frame, settle, marked: html.cls.has("shell-test-on"), viewer: viewer && viewer.textContent,
    bandText: band ? band.childNodes.filter((x) => !x.cls.has("shell-test-band-note")).map((x) => x.textContent).join("") : null,
    bandPress: (w) => band && band.childNodes.filter((x) => x.tagName === "BUTTON" && x.textContent === w)[0],
    press: async (b) => { b.ls.click({ preventDefault() {}, stopPropagation() {} }); await settle() },
    summary: { band: !!band, marked: html.cls.has("shell-test-on"), tryPress: !!tryPress, viewer: viewer && viewer.textContent } };
}
