/* node brain/packages/shell/tests/firstrun_test.js · a new user's first screens. A list with no record at all draws its view's first
 *   steps: a card, each step its text then a real press (a Connection's connect, its done words once a connection of its provider is
 *   on) or the list's own command, drawn in the card instead of over the list. A list with Upcoming and Past opens on Upcoming while
 *   both are empty. A linked column with nothing of its kind readable leaves its cells empty and says so once over the list, with
 *   its connect press. Names here are the test's own. */
require("./compiled.js");
global.shellWords = require("../ui/words.js").shellWords;
global.shellWhen = require("../ui/when.js");
const host = require("../ui/host.js");
const path = require("path"), fs = require("fs");
const { execFileSync } = require("child_process");

let failed = 0;
function ok(name, good, why) { console.log((good ? "ok   " : "FAIL ") + name + (good ? "" : " " + JSON.stringify(why))); if (!good) failed++; }
const J = JSON.stringify;

// ── the first steps ─────────────────────────────────────────────────────────────────────────────────────────────────────
const CMD = { label: "Start one", connection: "rooms", call: "room.start", ask: "room_url", placeholder: "Paste a link" };
const FIRST = { title: "Get your first one in", steps: [
  { text: "Connect your diary, and rooms come in.", connect: { label: "Connect your diary", connection: "diary", provider: "diary" }, done: "Your diary is connected." },
  { text: "Or start one now.", command: "on" }] };
let f = host.firstBlock(FIRST, CMD, []);
const kinds = (n) => (n.kids || []).map((k) => k.c + (k.p && k.p.value ? ":" + k.p.value : k.p && k.p.label ? ":" + k.p.label : ""));
ok("first: a card (section, look note) with its title", f && f.node.c === "section" && f.node.p.look === "note" && f.node.p.title === "Get your first one in", f);
ok("first: each step its text, then its press: the connect, then the list's own command", J(kinds(f.node)) === J(["text:Connect your diary, and rooms come in.", "press:Connect your diary", "text:Or start one now.", "command:Start one"]), kinds(f.node));
ok("first: the press goes to that Connection's connect, by its name only", f.node.kids[1].p.connection === "diary", f.node.kids[1]);
ok("first: the command is drawn in the card (took), with its ask", f.took === true && f.node.kids[3].p.call === "room.start" && f.node.kids[3].p.ask === "room_url", f);
f = host.firstBlock(FIRST, CMD, [{ provider: "diary", status: "active" }]);
ok("first: a connection of its provider on: its done words, no press", J(kinds(f.node)) === J(["text:Your diary is connected.", "text:Or start one now.", "command:Start one"]), kinds(f.node));
f = host.firstBlock(FIRST, CMD, [{ provider: "diary", status: "revoked" }]);
ok("first: one revoked is not on: the press stays", kinds(f.node)[1] === "press:Connect your diary", kinds(f.node));
f = host.firstBlock(FIRST, CMD, null);
ok("first: connections not known: the press stays", kinds(f.node)[1] === "press:Connect your diary", kinds(f.node));
f = host.firstBlock(FIRST, null, []);
ok("first: no command of the list's own: that step is left out, nothing taken", f && !f.took && J(kinds(f.node)) === J(["text:Connect your diary, and rooms come in.", "press:Connect your diary"]), f);
ok("first: a connect to no Connection name, no title, no steps or not a spec: none",
   host.firstBlock({ title: "T", steps: [{ text: "x", connect: { label: "L", connection: "https://x" } }] }, null, []).node.kids.length === 1
   && host.firstBlock({ steps: FIRST.steps }, CMD, []) === null && host.firstBlock({ title: "T" }, CMD, []) === null && host.firstBlock("x", CMD, []) === null
   && host.firstBlock({ title: "T", steps: [{ command: "on" }] }, CMD, []) === null);

// the page: the card where Getting started goes, over the list; the command not twice
const table = { columns: [{ key: "title", label: "Room", as: "ref" }], sort: "" };
f = host.firstBlock(FIRST, CMD, []);
const pg = host.listPage("Rooms", [], table, f.took ? null : CMD, null, null, f.node, null, null, "Room", null, null, null, null, null);
const pk = pg.page.kids.map((k) => k.c + (k.p && k.p.look ? ":" + k.p.look : ""));
ok("listPage: the first steps' card over the list, and no second command over it", J(pk) === J(["section:note", "table"]), pk);

// ── Upcoming or Past ────────────────────────────────────────────────────────────────────────────────────────────────────
const up = { key: "u", shell_next: "on" }, past = { key: "p" }, live = { key: "l", shell_live: "on" }, later = { key: "z", shell_later: "on" };
ok("both tabs empty: Upcoming, never an empty Past", host.upcomingTab([], undefined).when === "up");
ok("only rows still to come later (neither tab): Upcoming", host.upcomingTab([later], undefined).when === "up");
ok("a row ahead: Upcoming", host.upcomingTab([up, past], undefined).when === "up");
ok("a live row: Upcoming", host.upcomingTab([live, past], undefined).when === "up");
ok("only past rows: Past", host.upcomingTab([past], undefined).when === "past");
ok("the tab asked for wins", host.upcomingTab([up], "past").when === "past" && host.upcomingTab([], "past").when === "past");
const ut = host.upcomingTab([up, past, live, later], undefined);
ok("its rows: Upcoming ahead and live, Past neither ahead nor later", J(ut.up.map((r) => r.key)) === J(["u", "l"]) && J(ut.past.map((r) => r.key)) === J(["p", "l"]), ut);

// ── a linked column with nothing of its kind readable ───────────────────────────────────────────────────────────────────
const D = { link: 105, dir: "out", kind: "Room", newest: "started_at", count: "rooms", searched: [{ name: "rooms" }],
            connect: { label: "Connect your diary", connection: "diary", provider: "diary" },
            says: { never: "Never", off: "Last seen fills in once your rooms come in.", cut: "CUT", hidden: "HID", unread: "UNR", unknown: "UNK" } };
const spec = host.linkedSpec({ linked: { last_seen: D } });
const ans = { nodes: [{ id: "a", links: [] }, { id: "b", links: [] }] };
let v = host.linkedValues(spec, ans, ["a", "b"], "Can't check", { any: false, conns: [] });
ok("off: each row marked off for the column and its count", v.a.shell_off === "|last_seen|rooms|" && v.b.shell_off === "|last_seen|rooms|", v);
ok("off: the value is still its words, for a record's own page", v.a.last_seen === D.says.off, v.a);
ok("off: no connection of its provider on: no on mark", v.a.shell_off_on === undefined, v.a);
v = host.linkedValues(spec, ans, ["a"], "Can't check", { any: false, conns: [{ provider: "diary", status: "active" }] });
ok("off with its provider on: marked so, so the line has no press", v.a.shell_off_on === "|last_seen|", v.a);
v = host.linkedValues(spec, ans, ["a"], "Can't check", { any: true, conns: [] });
ok("read whole, nothing linked: never, in the cell as before, no off mark", v.a.last_seen === "Never" && v.a.shell_off === undefined, v.a);

const note = host.noteBlock([{ title: "Last seen", text: D.says.off, connect: { label: "Connect your diary", connection: "diary" } }]);
ok("note: a bare section, its words as a note, then the connect press", note && note.c === "section" && note.p.look === "bare"
   && J(kinds(note)) === J(["text:" + D.says.off, "press:Connect your diary"]) && note.kids[0].p.look === "note" && note.kids[1].p.connection === "diary", note);
ok("note: no connect: its words alone; none: nothing", J(kinds(host.noteBlock([{ title: "T", text: "Words." }]))) === J(["text:Words."]) && host.noteBlock([]) === null);
const pg2 = host.listPage("Rooms", [{ key: "a", title: "A", last_seen: "" }], table, CMD, null, null, null, null, null, "Room", null, null, null, null, note);
const pk2 = pg2.page.kids.map((k) => k.c + (k.p && k.p.look ? ":" + k.p.look : ""));
ok("listPage: the note right over the list, under the command", J(pk2) === J(["command", "section:bare", "table"]), pk2);

// the engine names no Connection, no package and none of these words
// (sidebar.js has a Settings row of its own for the calendar)
const src = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8"), side = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
ok("the engine holds none of the packages' first-step or note words, and the list page no Connection's name",
   ["Connect your calendar", "Get your first meeting in", "fills in once"].every((w) => (src + side).indexOf(w) < 0) && !/["\/]calendar["\/]/.test(src));

(async function () {
  const shell = require("../ui/compose.js");
  const contract = JSON.parse(execFileSync("python3", ["-c", [
    "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
    "from pkg.compiler import compile_package",
    "print(compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json'].decode())"].join("\n")],
    { cwd: path.resolve(__dirname, "../../../installer") }));
  ok("compose's check takes the page with the first steps", shell.check(pg, contract).length === 0, shell.check(pg, contract));
  ok("compose's check takes the page with the note", shell.check(pg2, contract).length === 0, shell.check(pg2, contract));

  // the packages' own data, as compiled: Meetings' first step, where People and Companies looked
  const got = JSON.parse(execFileSync("python3", ["-c", [
    "import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES", "from pkg.disk import from_disk",
    "from pkg.compiler import compile_package", "b = from_disk(PACKAGES, SAMPLES)",
    "c = json.loads(compile_package(b, 'calls')['types/Meeting.json'])", "p = compile_package(b, 'people')",
    "print(json.dumps({'first': c['list_view'].get('first'), 'person': json.loads(p['types/Person.json'])['list_view']['linked']['last_met'], 'company': json.loads(p['types/Company.json'])['list_view']['linked']['last_met']}))"].join("\n")],
    { cwd: path.resolve(__dirname, "../../../installer") }));
  ok("Calls: Meetings' first step compiles: Start a meeting, its brand left to the page", got.first && got.first.steps.length === 1
     && got.first.steps[0].command === "on" && /\{brand\}/.test(got.first.steps[0].text) && !/Vexa/.test(JSON.stringify(got.first)), got.first);
  ok("People: Last talked and Last contact name where they looked, the calendar's provider with it, and their off words name no brand",
     [got.person, got.company].every((d) => d.searched.map((x) => x.name).join() === "calls,calendar" && d.searched[1].provider === "calendar" && !/Vexa/.test(d.says.off) && !/Can.t check/.test(d.says.off)), [got.person, got.company]);
  console.log(failed ? failed + " failed" : "firstrun all passed");
  process.exit(failed ? 1 : 0);
})();
