// node brain/packages/shell/tests/spaceshare_test.js · share.js: the guest's Join page, for an invite to one record
require("./compiled.js");   // the compiled words, loaded before anything draws
const s = require("../ui/share.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
const R = "11111111-1111-4111-8111-111111111111", P = "22222222-2222-4222-8222-222222222222";
const C1 = "0123456789abcdef0123456789abcdef", C2 = "fedcba9876543210fedcba9876543210";

ok("what a statement is bound to: this record and this invite, no other", s.shareCtx(R, C1) !== s.shareCtx(R, C2) && s.shareCtx(R, C1) !== s.shareCtx(P, C1) && s.shareCtx(R, C1).includes(C1), s.shareCtx(R, C1));
(async () => {
  const ST = (n) => "eyJ2IjoxLCJwZXJzb24iOiJ" + n + "." + "ab".repeat(32), CTX = s.shareCtx(R, C1);
  class N {
    constructor(t) { this.tagName = t; this.className = ""; this.kids = []; this._t = ""; this.on = {}; this.attrs = {}; this.hidden = false }
    appendChild(c) { c.parent = this; this.kids.push(c); return c } remove() { if (this.parent) this.parent.kids.splice(this.parent.kids.indexOf(this), 1) }
    get textContent() { return this._t + this.kids.map((k) => k.textContent).join("") } set textContent(v) { this.kids = []; this._t = String(v) }
    setAttribute(k, v) { this.attrs[k] = v } addEventListener(t, f) { this.on[t] = f } querySelector() { return null }
    all(c) { const o = []; (function r(n) { n.kids.forEach((k) => { if (k.className.split(" ").includes(c)) o.push(k); r(k) }) })(this); return o }
  }
  const page = (search) => ({ createElement: (t) => new N(t), defaultView: { location: { search, origin: "https://b.test", pathname: "/" } } });
  // the guest's Join page: it asks the core for the statement about the guest's own address, bound to this record and invite
  const join = async (b, rec, code) => { const slot = new N("main"); const box = s.drawJoin(page("?p=join"), b, rec, code, slot); if (box.all("shell-ref-move-main")[0]) box.all("shell-ref-move-main")[0].on.click(); await new Promise((r) => setTimeout(r, 0)); return box };
  const asked = [], jb = { whoami: async () => ({ caller: P, node: { id: P, body: JSON.stringify({ kind: "Person", email: "S@x.test" }) } }),
    whoAttest: async (email, record, ctx) => { asked.push([email, record, ctx]); if (email !== "s@x.test") throw new Error("that is not the address a sign-in last verified for you"); return { statement: ST("p"), exp: 1 } } };
  let jx = await join(jb, R, C1), link = (jx.all("shell-share-url")[0] || {}).value || "";
  ok("Join: it asks for its own address's statement, for this record and invite", JSON.stringify(asked) === JSON.stringify([["s@x.test", R, CTX]]), asked);
  ok("Join: the link back carries the statement and the code, never a Person id or an address", link.includes("?o=" + R + "&share=" + ST("p") + "&c=" + C1) && !link.includes("&share=" + P) && !/s@x\.test/i.test(link.split("?o=")[1] || ""), link);
  jx = await join(Object.assign({}, jb, { whoami: async () => ({ caller: P, node: { id: P, body: { kind: "Person", email: "liar@x.test" } } }) }), R, C1);
  ok("Join: an address the sign-in never verified gets the core's refusal and no link", /not the address a sign-in/.test(jx.textContent) && jx.all("shell-share-url").length === 0, jx.textContent);
  jx = await join(Object.assign({}, jb, { whoAttest: undefined }), R, C1);
  ok("Join: with no core door, the bad-link line and no press", jx.all("shell-empty").length === 1 && jx.all("shell-ref-move-main").length === 0);
  jx = await join(jb, R, "nope");
  ok("Join: a bad code, the bad-link line", jx.all("shell-empty").length === 1);
  console.log(fails ? fails + " failed" : "all ok"); process.exitCode = fails ? 1 : 0;
})();

const W = s.shareWords("Share|How");
ok("words from the page replace the Shell's in order", W.share === "Share" && W.how === "How" && W.copy === "Copy link" && W.let_in === "Let in", W);
const src = require("fs").readFileSync(require("path").join(__dirname, "../ui/share.js"), "utf8");
ok("no address goes in a link", !/&se=|&sn=|email=/.test(src.replace(/\/\*[\s\S]*?\*\//g, "")));
ok("no code is made here, and none by chance", !/Math\.random/.test(src));

