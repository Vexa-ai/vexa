// node brain/packages/shell/tests/record_actions_test.js · the record page's Open actions box and Last call card: rows, chips, the copy
// press from the action's id only, the safety of every link, the empty states, through the module functions and C.draw with the
// compiled contract. Test data only, all of it invented.
const fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
require("./compiled.js");
const C = require("../ui/compose.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
let htmlSet = 0;
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {},
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) { htmlSet++ }, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  appendChild(c) { if (c.parentNode && c.parentNode.children) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c },
  insertBefore(c, ref) { this.appendChild(c); const i = this.children.indexOf(ref); if (i >= 0) { this.children.pop(); this.children.splice(i, 0, c) } return c }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {},
  querySelector(sel) { const c = sel.replace(/^\./, ""); return find(this, c, true) }, querySelectorAll() { return [] } }; return e }
const doc = { createElement: El, createTextNode: (t) => ({ textContent: String(t) }) };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const anchors = (e, out = []) => { if (e && e.tagName === "a") out.push(e); ((e && e.children) || []).forEach((x) => anchors(x, out)); return out };
const rec = (id) => "/?o=" + id.toLowerCase();
const tools = { avatar: (n, url, sq, size) => { const a = El("span"); a.className = "shell-avatar-x"; a.setAttribute("data-size", size); a.textContent = "AV"; return a },
  href: (to) => C.linkOf(to, rec) };
const A1 = "11111111-2222-3333-4444-555555555555", A2 = "22222222-2222-3333-4444-555555555555", CALL = "33333333-2222-3333-4444-555555555555",
  MAIL = "44444444-2222-3333-4444-555555555555", PROOF = "55555555-2222-3333-4444-555555555555", evil = "<img src=x onerror=alert(1)>";

// 1 · Open actions: “Open actions · n”, one box, a row each
const acts = [
  { name: "Send three seed lists", to: A1, who: "Ana Example", at: "in 1–2 weeks", src: "First call", src_to: CALL, ref: "@vexa/evil/../steal" },
  { name: "Send the quote", to: A2, who: "Tom", at: "2026-12-10", src: "Quote email", src_to: MAIL, src_icon: "mail" },
  { name: "Book the demo", to: A1.replace("1111", "6666"), who: "Leo", at: "done", proof: "Booked", proof_to: PROOF, src: "First call", src_to: CALL },
  { name: "Unknown glyph", to: A2, who: "Leo", src: "x", src_to: CALL, src_icon: "<svg onload=x>" },
  { name: "", to: A1 } ];
const S = C.actions(doc, acts, tools), rows = all(S, "shell-ar");
ok("heading “Open actions · 4” (words from ShellWords; a row with no name left out)", find(S, "shell-blk-head").textContent === "Open actions · 4", find(S, "shell-blk-head").textContent);
ok("ONE bordered box holding the rows", all(S, "shell-bx").length === 1 && rows.length === 4 && rows.every((r) => r.parentNode === find(S, "shell-bx")), rows.length);
ok("a 22 px face of who first", rows.every((r) => r.children[0].cls.has("shell-avatar-x") && r.children[0].getAttribute("data-size") === "22"), null);
ok("the action text links to its record", find(rows[0], "shell-ar-tx").tagName === "a" && find(rows[0], "shell-ar-tx").getAttribute("href") === "/?o=" + A1
  && find(rows[0], "shell-ar-tx").textContent === "Send three seed lists", null);
ok("muted “who · at”; a time said as a day", find(rows[0], "shell-ar-mu").textContent === "Ana Example · in 1–2 weeks" && /^Tom · 10 Dec/.test(find(rows[1], "shell-ar-mu").textContent), find(rows[1], "shell-ar-mu").textContent);
const cp = find(rows[0], "shell-cref");
ok("the copy press: a button, its ref built from the action's id, never the stored ref", cp && cp.tagName === "button" && /\/11111111-2222-3333-4444-555555555555\/view$/.test(cp.getAttribute("data-ref"))
  && !/evil|steal/.test(cp.getAttribute("data-ref")) && cp.getAttribute("aria-label") === "Copy ref", cp && cp.attrs);
ok("no src_icon declared: the play glyph linking src_to, its words", find(rows[0], "shell-src-play") && find(rows[0], "shell-play").getAttribute("href") === "/?o=" + CALL
  && find(rows[0], "shell-play").textContent === "First call" && find(rows[0], "shell-icon-play"), null);
ok("src_icon mail (declared by the package): the mail glyph", find(rows[1], "shell-src-mail") && find(rows[1], "shell-icon-mail") && !find(rows[1], "shell-icon-play") && find(rows[1], "shell-play").getAttribute("href") === "/?o=" + MAIL, null);
ok("an unknown src_icon: the default play glyph, never its text as a class", find(rows[3], "shell-src-play") && find(rows[3], "shell-icon-play") && ![...find(rows[3], "shell-play").cls].some((c) => /svg|onload/.test(c)), null);
ok("done: struck (shell-ar-done), the green proof chip linking proof_to, no source chip", rows[2].cls.has("shell-ar-done") && find(rows[2], "shell-proof").getAttribute("href") === "/?o=" + PROOF
  && find(rows[2], "shell-proof").textContent === "Booked" && find(rows[2], "shell-icon-check") && !find(rows[2], "shell-play") && !rows[0].cls.has("shell-ar-done"), null);

// 2 · the safety of links: refused addresses draw spans, never an href; text stays text
const BAD = ["javascript:alert(1)", "//evil.test", "/\\evil.test", "HTTPS://x", "#x", "/path", "@vexa/actions/x", evil];
const B = C.actions(doc, BAD.map((h) => ({ name: evil, to: h, who: evil, at: evil, src: "x call", src_to: h, proof: "", ref: h }))
  .concat([{ name: "done", to: "not-an-id", who: "a", proof: "p", proof_to: "javascript:x" }]), tools);
ok("no link for any refused address (action, source, proof)", anchors(B).length === 0, anchors(B).map((a) => a.attrs.href));
ok("no copy press without a record id (never from stored text)", all(B, "shell-cref").length === 0, null);
ok("untrusted words as text, no innerHTML", find(B, "shell-ar-tx").textContent === evil && htmlSet === 0, null);
const W = C.actions(doc, [{ name: "web", to: "https://ok.test/a", src: "call", src_to: "https://ok.test/b" }], tools);
ok("an https address passes, with rel=noopener noreferrer", anchors(W).length === 2 && anchors(W).every((a) => a.attrs.rel === "noopener noreferrer"), anchors(W).map((a) => a.attrs));

// 3 · Last call: a card that links to the call
const L = C.lastcall(doc, { title: "Seed catalogue", at: "2026-12-03T10:15:00Z", to: CALL,
  quotes: [{ text: "We would like to start in spring.", who: "Ruth", at: "754" }, { text: "Both greenhouses matter to us.", who: "Ruth", at: "20:00" }, { text: "third", who: "x", at: "1" }] }, tools);
const card = find(L, "shell-cc");
ok("heading “Last call”", find(L, "shell-blk-head").textContent === "Last call", null);
ok("the whole card is ONE link to the call", card.tagName === "a" && card.getAttribute("href") === "/?o=" + CALL && anchors(L).length === 1, null);
ok("no icon declared: the default camera, the bold title, when muted (said as a day and time)", find(card, "shell-icon-camera") && find(card, "shell-cc-title").tagName === "b"
  && find(card, "shell-cc-title").textContent === "Seed catalogue" && /3 Dec/.test(find(card, "shell-cc-when").textContent) && /10:15/.test(find(card, "shell-cc-when").textContent), find(card, "shell-cc-when").textContent);
const qs = all(card, "shell-cc-q");
ok("two quotes at most, each a q line, “who, m:ss” muted (seconds said as m:ss)", qs.length === 2 && qs[0].tagName === "q" && find(qs[0], "shell-cc-by").textContent === "Ruth, 12:34"
  && find(qs[1], "shell-cc-by").textContent === "Ruth, 20:00" && qs[0].textContent.indexOf("We would like") === 0, qs.map((q) => q.textContent));
const LI = C.lastcall(doc, { title: "t", to: CALL, icon: "play" }, tools), LU = C.lastcall(doc, { title: "t", to: CALL, icon: "nope" }, tools);
ok("Lastcall icon: a declared glyph drawn instead of the camera; unknown falls back to the camera", find(LI, "shell-icon-play") && !find(LI, "shell-icon-camera") && find(LU, "shell-icon-camera"), null);
const LB = C.lastcall(doc, { title: evil, to: "javascript:alert(1)", quotes: [{ text: evil }] }, tools);
ok("a refused call address: no link, the card a span; text as text", anchors(LB).length === 0 && find(LB, "shell-cc").tagName === "span" && find(LB, "shell-cc-title").textContent === evil && htmlSet === 0, null);

// 4 · the empty states: nothing drawn
const E1 = C.actions(doc, [], tools), E2 = C.actions(doc, null, tools), E3 = C.lastcall(doc, { to: CALL, quotes: [] }, tools), E4 = C.lastcall(doc, null, tools);
ok("no actions: a hidden section, no heading", E1.hidden && E2.hidden && !find(E1, "shell-blk-head"), null);
ok("no title and no quotes: no card", E3.hidden && E4.hidden && !find(E3, "shell-cc"), null);
const QO = C.lastcall(doc, { quotes: [{ text: "only a quote" }] }, tools);
ok("quotes with no title: the card still drawn, no by-line for a quote with no who/at", !QO.hidden && find(QO, "shell-cc-q") && !find(QO, "shell-cc-by"), null);

// 5 · the contract and C.draw through the compiled Shell
const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const ai = K.components.actions && K.components.actions.props.items, lc = K.components.lastcall && K.components.lastcall.props;
ok("contract: Actions.items names name, to, who, at, src, src_to, src_icon, proof, proof_to, ref", ai && ["name", "to", "who", "at", "src", "src_to", "src_icon", "proof", "proof_to", "ref"].every((f) => ai.fields.indexOf(f) >= 0), ai);
ok("contract: Lastcall title, at, to, icon, quotes (text, who, at)", lc && lc.title && lc.at && lc.to && lc.icon && ["text", "who", "at"].every((f) => lc.quotes.fields.indexOf(f) >= 0), lc && Object.keys(lc));
const comp = (kids) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Ruth" }, kids: kids } });
(async function () {
  try {
    const parts = [{ c: "actions", p: { items: acts.slice(0, 3).concat([{ name: "bad", to: "javascript:x", src: "call", src_to: "//evil.test" }]) } },
      { c: "lastcall", p: { title: "Seeds", at: "2026-12-03T10:15:00Z", to: CALL, quotes: [{ text: "q", who: "R", at: "61" }] } }];
    const bad = C.check(comp(parts), K);
    ok("check: actions and lastcall pass", bad.length === 0, bad);
    const d = await C.draw(doc, comp(parts), K, { ask: async () => ({}) }, "c1");
    const as = anchors(d.el).filter((a) => a.cls.has("shell-ar-tx") || a.cls.has("shell-play") || a.cls.has("shell-proof") || a.cls.has("shell-cc"));
    ok("drawn: the box and card, every link through the real filters (records only, refused ones none; a done row its proof alone)", find(d.el, "shell-acts") && find(d.el, "shell-cc") && as.length === 7
      && as.every((a) => /^\/\?o=[0-9a-f-]{36}$/.test(a.attrs.href)), as.map((a) => a.attrs.href));
    ok("drawn: copy presses only for the three record ids", all(d.el, "shell-cref").length === 3 && find(find(d.el, "shell-cc"), "shell-cc-by").textContent === "R, 1:01", d.refusals);
    const d2 = await C.draw(doc, comp([{ c: "actions", p: { items: [] } }, { c: "lastcall", p: {} }]), K, { ask: async () => ({}) }, "c1");
    ok("drawn empty: nothing visible", !find(d2.el, "shell-ar") && !find(d2.el, "shell-cc"), null);
  } catch (e) { ok("draw ran", false, String(e && e.stack || e)) }

  // 6 · the code: no innerHTML, no words of its own, no type names; css on the Shell's tokens; the version
  const js = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8").split("function actions(")[1].split("function listRef(")[0];
  ok("actions()/lastcall(): no innerHTML, no literal words, no Type names", !/innerHTML/.test(js) && !/textContent\s*=\s*["']/.test(js) && !/["'](Person|Company|Call|Action|Email)["']/.test(js)
    && !/["'][^"'\n]*(Open actions|Last call)/.test(js), null);
  const css = require("./source.js").css(/shell-(acts|blk|blk-head|bx|ar|ar-[a-z]+|cref|play|proof|cc|cc-[a-z]+)\b/);
  ok("css: the Shell's existing tokens only, no colour of its own", css.length > 500 && !/#[0-9a-f]{3,8}\b|rgba?\(/i.test(css) && /var\(--border\)/.test(css) && /var\(--success-text\)/.test(css) && /var\(--text-3\)/.test(css)
    && !/var\(--(ink|ink-2|line|line-2|surface|good|good-soft|warn-ink)\)/.test(css), null);
  ok("css: 26 px pill chips, 12 px box radius, 10px 14px rows, a 2 px quote rule", /\.shell-play, \.shell-proof \{[^}]*height: 26px/.test(css) && /\.shell-bx \{[^}]*border-radius: 12px/.test(css)
    && /\.shell-ar \{[^}]*padding: 10px 14px/.test(css) && /\.shell-cc-q \{[^}]*border-left: 2px solid var\(--border\)/.test(css), null);
  const pkg = require("./source.js").source;
  const pal = pkg.split("class ShellColors")[1].split("\nclass ")[0];
  ok("palette: one name per colour, fill declared once", ["ink", "ink_2", "line", "line_2", "surface", "good", "good_soft", "warn_ink"].every((t) => !new RegExp("\\n    " + t + " = \\(").test(pal)) && (pal.match(/\n    fill = \(/g) || []).length === 1, null);
  ok("actions()/lastcall(): no call/email words in the logic (glyphs are declared)", !/src_kind|["']email["']|["']call["']/.test(js), null);
  ok("Shell names its version", /"Shell", "(1\.99\.\d+|[2-9]\.\d+\.\d+)"/.test(pkg), null);
  console.log(fails ? fails + " failed" : "record actions all passed"); process.exit(fails ? 1 : 0);
})();
