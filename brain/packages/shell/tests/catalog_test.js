// The view catalog (view.catalog.json) and what is generated from it: ui/catalog.js is up to date, and it says what pkg/catalog.py
// says (the same keywords): a page or a view that fits passes, a bad block is one pointer and one sentence. compose.js runs it beside.
const assert = require("assert"), path = require("path"), cp = require("child_process");
const HERE = path.join(__dirname, "..");
cp.execFileSync("python3", [path.join(HERE, "tools/catalog_gen.py"), "--check"], { stdio: "inherit" });
const C = require("../ui/catalog.js"), compose = require("../ui/compose.js");
assert.strictEqual(C.version, require("../view.catalog.json").version);
const ok = { c: "frame", p: { title: { read: "it", of: "/name" } }, kids: [{ c: "section", p: { title: "Rules", look: "plain" }, kids: [{ c: "text", p: {} }] }] };
assert.deepStrictEqual(C.page(ok, "/page"), []);
assert.deepStrictEqual(C.page({ c: "nope" }, "/page")[0][0], "/page/c");
assert.deepStrictEqual(C.page({ c: "section", p: { title: "x", zz: 1 } }, "/page"), [["/page/p/zz", "is not a key it may hold"]]);
assert.deepStrictEqual(C.page({ c: "section", p: {} }, "/page"), [["/page/p", "needs title"]]);
assert.deepStrictEqual(C.page({ c: "frame", p: { title: "t" }, kids: [{ c: "shell_cant" }] }, "", function (n) { return n.c === "shell_cant" }), []);
assert.strictEqual(C.misfit("collection", { name: ["title"], empty: "Nothing yet" }, "/view"), null);
assert.deepStrictEqual(C.misfit("collection", { faces: 1 }, "/view"), ["/view/faces", "is not a key it may hold"]);
assert.deepStrictEqual(C.misfit("collection", { group: "due" }, "/view"), ["/view", "needs as"]);
assert.deepStrictEqual(C.misfit("nav", { label: "x", kind: "A", reads: "waiting" }, ""), ["", "must fit exactly one of its 2 forms"]);
// data only, as pkg/catalog.py (and its tests): no raw HTML, no script link, no link to another origin, keys too
const d = (v) => C.misfit("collection", v, "/view");
for (const s of ["<script>x</script>", "<img src=x onerror=1>", "</div>", "<!-- x", "<b>bold", "<x a=1>", "<svg/onload=1>",
  "javascript:alert(1)", " Java\tScript:x", "vbscript:x", "data:text/html,x", "http://evil.example", "//evil.example",
  "mailto:a@b", "file:///etc/passwd", "/\\evil.example", "\\\\evil.example", "\\/evil.example", "http:\\\\evil.example",
  "<x/onfocus=alert(1) autofocus tabindex=1>", "<details/open/ontoggle=alert(1)>", "<x.y onclick=alert(1)>",
  "<a.b/onclick=1>", "<x:y.z\tonclick=1>"]) {
  const e = d({ empty: s }); assert.ok(e && e[0] === "/view/empty", "refused as not data: " + JSON.stringify(s) + " " + JSON.stringify(e));
}
for (const s of ["How many <kind>?", "<package>@<version>", "a < b and c > d", "Your data: each service", "Note: it is",
  "https://vexa.ai/x", "HTTPS://vexa.ai", "/v1/bytes/1", "?o=1", "#part"]) assert.strictEqual(C.data({ t: s }, "/view"), null, "words pass: " + s);
// the raw-HTML guard is linear: a long value of a tag name and spaces with no = stays fast (it runs on every string of a page)
for (const s of ["<zq" + " ".repeat(200000), "<zq" + "/ ".repeat(100000), ("<zq " + "b ".repeat(50)).repeat(2000)]) {
  const t0 = process.hrtime.bigint(), r = C.data(s, ""), took = Number(process.hrtime.bigint() - t0) / 1e9;
  assert.ok(took < 0.5 && r === null, "a long value is judged fast: " + s.length + " chars, " + took + " s");
}
assert.deepStrictEqual(C.data({ "<script>": 1 }, "/view"), ["/view/<script>", "is a key that holds raw HTML"]);
assert.deepStrictEqual(C.data({ l: ["ok", "//x"] }, "/view")[0], "/view/l/1");
assert.deepStrictEqual(C.page({ c: "section", p: { title: "<iframe src=x>" } }, "/page"), [["/page/p/title", "holds raw HTML"]]);
// a pattern never runs on a string over 2000 characters; a $ref names only the part's own $defs
assert.deepStrictEqual(C.misfit("collection", { board: { name: "n", owner: "a".repeat(2001) } }, "/view").slice(1), ["is over 2000 characters, past what a pattern is run on"]);
assert.deepStrictEqual(C.page({ c: "toString" }, "/page")[0][0], "/page/c");
assert.deepStrictEqual(C.page({ c: "constructor" }, "/page")[0][0], "/page/c");
// the generator refuses a catalog whose const or enum is not data, and a symlinked file
{
  const fs = require("fs"), os = require("os"), t = fs.mkdtempSync(path.join(os.tmpdir(), "catgen-"));
  fs.mkdirSync(path.join(t, "tools")); fs.mkdirSync(path.join(t, "ui"));
  fs.copyFileSync(path.join(HERE, "tools/catalog_gen.py"), path.join(t, "tools/catalog_gen.py"));
  fs.copyFileSync(path.join(HERE, "tools/save_calls.json"), path.join(t, "tools/save_calls.json"));
  const run = () => cp.spawnSync("python3", ["-I", path.join(t, "tools/catalog_gen.py")], { encoding: "utf8" });
  const put = (cat) => fs.writeFileSync(path.join(t, "view.catalog.json"), JSON.stringify(cat));
  put({ version: 1, parts: { collection: { enum: ["a", "<iframe>"] } } });
  let r = run(); assert.ok(r.status !== 0 && /\/parts\/collection\/enum\/1 holds raw HTML/.test(r.stderr), r.stderr);
  put({ version: 1, parts: { collection: { const: "javascript:x" } } });
  r = run(); assert.ok(r.status !== 0 && /\/parts\/collection\/const/.test(r.stderr), r.stderr);
  // a saved name goes only through the calls the generator fixes: any other call, connection or argument is refused
  const whole = JSON.parse(fs.readFileSync(path.join(HERE, "view.catalog.json"), "utf8"));
  for (const x of [{ connection: "vexa-meetings", call: "bot.start", arg: "bot_name", when: "save" }, { connection: "mailbox", call: "account.bot_name", arg: "bot_name", when: "save" }, { connection: "vexa-meetings", call: "account.bot_name", arg: "webhook_url", when: "save" }]) {
    const c = JSON.parse(JSON.stringify(whole)); c.parts.brand.const.push(x); put(c);
    r = run(); assert.ok(r.status !== 0 && /saves through a call that is not fixed here/.test(r.stderr), r.stderr); assert.ok(!fs.existsSync(path.join(t, "ui/catalog.js")), "nothing written");
  }
  fs.copyFileSync(path.join(HERE, "view.catalog.json"), path.join(t, "view.catalog.json"));
  fs.symlinkSync(path.join(t, "elsewhere.js"), path.join(t, "ui/catalog.js"));
  r = run(); assert.ok(r.status !== 0 && /ui\/catalog\.js is not a plain file/.test(r.stderr), r.stderr);
  fs.unlinkSync(path.join(t, "ui/catalog.js")); r = run(); assert.strictEqual(r.status, 0, r.stderr);
  fs.rmSync(t, { recursive: true, force: true });
}
// beside: the hand check's answer is unchanged, and the two agree on a good page
const contract = { v: "composition.v1", components: { frame: { props: { title: { type: "text", required: true } }, kids: true },
  section: { props: { title: { type: "text", required: true }, look: { type: "text", enum: ["plain", "bare", "note"] } }, kids: true }, text: { props: {}, kids: false } } };
const before = compose.beside().pages;
compose.check({ v: "composition.v1", reads: { it: { call: "read" } }, page: ok }, contract);
assert.strictEqual(compose.beside().pages, before + 1);
// fill: only holes are filled; a value goes in as it is, never read as a template
{
  const F = require("../ui/catalog.js").fill;
  const sec = F("section.rows", { title: "T", items: [{ hole: "title" }], empty: "E" });
  assert.deepStrictEqual(sec.kids[0].p.items, [{ hole: "title" }], "a value that looks like a hole is put in as it is");
  assert.ok(!("look" in sec.p), "a hole with no value leaves its prop out");
  assert.strictEqual(F("section.rows", { title: "T", look: null }).p.look, undefined, "null is no value");
  const pg = F("page.home", { title: "P", sections: [{ c: "a" }, null, { c: "b" }], counts: null, command: { c: "command", p: {} } });
  assert.deepStrictEqual(pg.kids.map((k) => k.c), ["command", "a", "b"], "each puts in the list's items, in order; null items and empty holes left out");
  for (const bad of ["$comment", "nope", "toString", "__proto__", "constructor", 1, null]) assert.strictEqual(F(bad, {}), null, "no template: " + String(bad));
  const a1 = F("show_all", { title: "x" }), a2 = F("show_all", { title: "y" });
  a1.p.title = "changed"; assert.strictEqual(F("show_all", { title: "z" }).p.title, "z", "the catalog's template is copied, never changed");
  assert.strictEqual(a2.p.title, "y");
  const v = { title: "o" }; Object.setPrototypeOf(v, { lede: "from a prototype" });
  assert.ok(!("lede" in F("page.home", v).p), "a value only from the values' own keys");
  // a template's own __proto__ key (JSON can carry one) is never copied: it would set the copy's prototype
  const src = require("fs").readFileSync(require("path").join(__dirname, "../ui/catalog.js"), "utf8");
  assert.ok(/if \(k === "__proto__"\) return;/.test(src), "fill skips a __proto__ key");
}
console.log("catalog_test: all passed");
