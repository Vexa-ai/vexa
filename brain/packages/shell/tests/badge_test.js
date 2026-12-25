// node brain/packages/shell/tests/badge_test.js · Badge and Sources
const fs = require("fs"), path = require("path");
const C = require("../ui/compose.js"), W = require("../ui/words.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
W.setWords({ labels: { copied: "Copied" }, sentences: { ref_at: "@vexa", badge_private: "Private", badge_public: "Public", badge_stale: "Stale", badge_fresh: "Up to date", badge_update: "Update" }, missing: "—" });
const tierOf = (r) => find(C.sources(doc, [Object.assign({ name: "x" }, r)], {}), "shell-source-meta").textContent;
let htmlSet = 0;
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false,
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), contains: (c) => s.cls.has(c) } },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v) },
  set innerHTML(v) { htmlSet++ },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return this.attrs[k] },
  appendChild(c) { c.parentNode = this; this.children.push(c); return c }, addEventListener(t, f) { this.ls[t] = f } }; return e }
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t }) };
const find = (e, c) => e.cls && e.cls.has(c) ? e : (e.children || []).map((x) => find(x, c)).find(Boolean) || null;
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };

const UP = { id: "0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000", label: "Update" };
const pb = C.badge(doc, { text: "Public" });
ok("a word: a grey text badge, no danger", pb.textContent === "Public" && pb.cls.has("shell-badge-text") && !pb.cls.has("shell-badge-danger"), pb.className);
const fresh = C.badge(doc, { dot: true, danger: false, label: "Up to date" });
ok("fresh: a dot that says so, not orange", fresh.cls.has("shell-badge-dot") && !fresh.cls.has("shell-badge-danger") && fresh.getAttribute("aria-label") === "Up to date", fresh.className);
ok("no words and no dot: no badge", C.badge(doc, { text: "" }) === null && C.badge(doc, {}) === null, null);
const dot = C.badge(doc, { dot: true, danger: true, label: "Stale", detail: "Ruth's email, read 8 days ago, due every 7", update: UP });
ok("stale: the dot is orange (danger)", dot.cls.has("shell-badge-danger"), dot.className);
dot.ls.mouseenter(); const d = find(dot, "shell-badge-detail");
ok("hover shows the detail", d && !d.hidden && d.textContent.indexOf("Ruth's email") === 0, d && d.textContent);
const up = find(d, "shell-ref-btn");
ok("Update is the ref press, intent update", up && up.getAttribute("data-ref") === "@vexa/0190aaaa-bbbb-7ccc-8ddd-eeeeffff0000/update", up && up.attrs);
dot.ls.mouseleave(); ok("leaving hides it", d.hidden === true, d.hidden);
dot.ls.click({ stopPropagation() {} }); ok("a tap opens the same detail as a sheet", !d.hidden && d.cls.has("shell-badge-sheet") && dot.getAttribute("aria-expanded") === "true", d.className);
dot.ls.mouseleave(); ok("pinned stays on leave", !d.hidden, d.hidden);
dot.ls.click({ stopPropagation() {} }); ok("a second tap closes it", d.hidden, d.hidden);

const evil = "<img src=x onerror=alert(1)>";
const s = C.sources(doc, [{ name: evil, tier: "private", stale: true, detail: evil, space: "Garden" }, { name: "example.com", tier: "public", stale: false }], {});
ok("sources: one line each", all(s, "shell-source").length === 2, null);
ok("untrusted words as text", find(s, "shell-source-name").textContent === evil && htmlSet === 0, htmlSet);
ok("warn only on the stale source", all(s, "shell-source-due").length === 1 && all(s, "shell-source-fresh").length === 1, null);

const src = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8"), a = src.indexOf("function badge("), b = src.indexOf("function listRef(");
const part = src.slice(a, b);
ok("the parts never use innerHTML", part.length > 100 && !/innerHTML/.test(part), null);
const sheet = require("./source.js").css;
ok("no emoji", !/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u.test(part + sheet(/^\.shell-(badge|source)/)), null);
const css = sheet(/^\.shell-(badge|source)/);
ok("one danger colour in the css", /shell-badge-danger \{ background: var\(--warning\)/.test(css) && !/\.shell-(badge|source)[^{]*\{[^}]*#[0-9a-f]{3,6}/i.test(css), null);
ok("tier: Public only when it says public", tierOf({ tier: "public" }) === "Public" && tierOf({ tier: "private" }) === "Private", tierOf({ tier: "public" }));
ok("tier: missing or undefined means Private", tierOf({}) === "Private" && tierOf({ tier: undefined }) === "Private" && tierOf({ tier: null }) === "Private", tierOf({}));
ok("no English fallbacks in compose.js", !/"(Private|Public|Stale|Up to date)"/.test(fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8")), null);
{ // a text badge (and the older tier pill) is grey text, no fill, no amber; no card or section has a tinted fill; long tokens wrap
  const CSS = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8"), rules = (sel) => CSS.split("}").filter((r) => r.split("{")[0].split(",").some((x) => x.trim().endsWith(sel))).map((r) => r.split("{")[1] || "");
  const filled = (b) => /background(-color)?\s*:\s*(?![\s]|none|transparent)/.test(b) || /warning|amber|danger|success/.test(b);
  ok("css: .shell-badge-text is grey text with no fill and no amber", rules(".shell-badge-text").length > 0 && rules(".shell-badge-text").every((b) => !filled(b)) && rules(".shell-badge-text").some((b) => /color: var\(--text-3\)/.test(b)), rules(".shell-badge-text"));
  ok("css: the tier pills (Private, Public) are grey text with no fill and no amber", [".shell-tier", ".shell-tier-private", ".shell-tier-public"].every((c) => rules(c).length && rules(c).every((b) => !filled(b))), [".shell-tier-private", ".shell-tier-public"].map(rules));
  ok("css: a note section (Next step) keeps its border and has no tinted fill", rules(".shell-section-note").length > 0 && rules(".shell-section-note").every((b) => !/background/.test(b)) && rules(".shell-section-note").some((b) => /border-color/.test(b)), rules(".shell-section-note"));
  ok("css: no section or card fill mixes in a tint", ![".shell-section", ".shell-card"].some((p) => CSS.replace(/\/\*[\s\S]*?\*\//g, "").split("}").some((r) => r.split("{")[0].split(",").some((x) => x.trim().split(/[\s>+~]+/).pop().startsWith(p)) && /background(-color)?:\s*color-mix/.test(r))), null);
  ok("css: the page title, its lede, meta and facts wrap long tokens", [".shell-head > .shell-title", ".shell-head-meta", ".shell-head > .shell-lede", ".shell-page-title", ".shell-page-facts"].every((c) => rules(c).some((b) => /overflow-wrap: anywhere/.test(b))), null);
}
console.log(fails ? fails + " failed" : "badge all passed"); process.exit(fails ? 1 : 0);
