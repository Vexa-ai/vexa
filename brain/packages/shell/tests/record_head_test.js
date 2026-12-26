// node brain/packages/shell/tests/record_head_test.js · the record head (ui/head.js): one row,
// the facts as Fields under it; no Update in the head; the old single fact line still draws; never innerHTML. Test data only.
const fs = require("fs"), path = require("path");
const C = require("../ui/compose.js"), H = require("../ui/head.js"), W = require("../ui/words.js");
require("./compiled.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
let htmlSet = 0;
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {},
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) { htmlSet++ }, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return this.attrs[k] }, removeAttribute(k) { delete this.attrs[k] },
  appendChild(c) { c.parentNode = this; this.children.push(c); return c }, insertBefore(c) { return this.appendChild(c) }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, querySelector() { return null }, querySelectorAll() { return [] } }; return e }
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t }) };
const find = (e, c) => e && e.cls && e.cls.has(c) ? e : ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null;
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const tools = { avatar: (n) => { const a = El("span"); a.className = "shell-avatar-x"; a.textContent = n.slice(0, 1); return a },
  refPress: (d, label, target, intent) => { const b = El("button"); b.className = "shell-ref-btn"; b.textContent = label; b.setAttribute("data-ref", target + "/" + intent); return b },
  words: { ref_update: "Update", record_facts: "Facts", record_fields: "Fields" } };

// the head: one row; the facts: Fields under it
const evil = "<img src=x onerror=alert(1)>";
const h = H.head(doc, { title: "Larkfield Corp", sub: "Sampletown · gardening", square: true, facts: [{ label: "Stage", value: "Qualified", aside: true }, { label: "Owner", value: evil, aside: true }, { label: "Empty", value: "", aside: true }],
  chips: [{ label: "Customer", ref: "t1" }], bar: "c1" }, tools);
const row = find(h, "shell-head");
ok("the head is one row: avatar, then title over the sub, then tags", row && row.children.length === 3 && row.children[0].cls.has("shell-avatar-x") && row.children[1].cls.has("shell-head-names")
  && row.children[2].cls.has("shell-head-tags") && find(row, "shell-page-title").textContent === "Larkfield Corp" && find(row, "shell-head-sub").textContent === "Sampletown · gardening", row && row.children.map((c) => c.className));
ok("tags are chips (view presses)", find(row, "shell-head-tags").children[0].getAttribute("data-ref") === "t1/view", null);
ok("no Update in the head: the page bar has it", !all(h, "shell-ref-btn").some((b) => /update$/.test(b.getAttribute("data-ref"))), null);
ok("no facts in the head row", !find(row, "shell-fields") && !find(row, "shell-field"), null);
const facts = all(h, "shell-field");
ok("Fields: a separate block after the head, a row per fact, an empty one left out", h.children[1] && h.children[1].cls.has("shell-fields") && facts.length === 2
  && find(facts[0], "shell-field-label").textContent === "Stage" && find(facts[0], "shell-field-value").textContent === "Qualified", facts.map((f) => f.textContent));
ok("Fields is a dl of dt and dd, named by the Shell's word", find(h, "shell-fields").tagName === "dl" && find(facts[0], "shell-field-label").tagName === "dt" && find(facts[0], "shell-field-value").tagName === "dd" && find(h, "shell-fields").getAttribute("aria-label") === "Fields", null);
ok("untrusted values as text", find(facts[1], "shell-field-value").textContent === evil && htmlSet === 0, htmlSet);
ok("no tags: no tag block", !find(H.head(doc, { title: "x", facts: [] }, tools), "shell-head-tags"), null);

// the old form: one line of text
const o = H.head(doc, { title: "Larkfield", facts: "Founded 2001 · 40 people" }, tools);
ok("the old fact line still draws, as one line", find(o, "shell-page-facts") && find(o, "shell-page-facts").textContent === "Founded 2001 · 40 people" && !find(o, "shell-fields"), null);

// through compose: check takes both forms, and draws them
const comps = { page: { props: { title: { type: "text", required: true }, facts: { type: "items", fields: ["label", "value"], text: true }, sub: { type: "text" }, image: { type: "text" },
  image_shape: { type: "text", enum: ["round", "square"] }, chips: { type: "items", fields: ["ref", "label", "image", "dashed"] }, bar: { type: "text" } }, kids: true } };
const K = { v: "composition.v1", components: comps };
const pageOf = (facts) => ({ v: "composition.v1", reads: {}, page: { c: "page", p: { title: "Larkfield", facts: facts, bar: "c1" } } });
ok("check: facts as items pass", C.check(pageOf([{ label: "Stage", value: "Won" }]), K).length === 0, C.check(pageOf([{ label: "Stage", value: "Won" }]), K));
ok("check: the old text line passes", C.check(pageOf("one line"), K).length === 0, C.check(pageOf("one line"), K));
ok("check: an unknown field in a fact is refused", C.check(pageOf([{ label: "a", value: "b", tone: "bad" }]), K).length === 1, null);
(async function () {
  try {
    const d1 = await C.draw(doc, pageOf([{ label: "Stage", value: "Won" }]), K, { ask: async () => ({}) }, "c1");
    ok("draw: a page's facts drawn as pairs (in the Facts box)", d1.el && all(d1.el, "shell-fact").length === 1 && find(d1.el, "shell-fact-value").textContent === "Won" && !all(d1.el, "shell-ref-btn").length, d1.refusals);
    const d2 = await C.draw(doc, pageOf("one line"), K, { ask: async () => ({}) }, "c1");
    ok("draw: the old line drawn", d2.el && find(d2.el, "shell-page-facts").textContent === "one line", d2.refusals);
  } catch (e) { ok("draw ran", false, String(e && e.stack || e)) }

  const src = fs.readFileSync(path.join(__dirname, "../ui/head.js"), "utf8");
  ok("head.js never uses innerHTML, and writes no words", !/innerHTML/.test(src) && !/textContent\s*=\s*["']/.test(src), null);
  const page = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8").split('n.c === "page"')[1].split("else if (n.c ===")[0];
  ok("compose's page part uses no innerHTML", page.length > 50 && !/innerHTML/.test(page), null);
  const css = require("./source.js").css(/^\.shell-(head|head-names|head-sub|head-tags?|fields?|field-[a-z]+)(?![\w-])/);
  ok("its css: no colour of its own, no danger", css.length > 1000 && !/#[0-9a-f]{3,8}\b|red|green|--danger|--warning/i.test(css), null);
  ok("its css: a ~56 px row; Fields 120 px label column, muted 12 px label, top border, 9 px padding", /\.shell-head \{[^}]*display: flex[^}]*min-height: 56px/.test(css)
    && /\.shell-field \{[^}]*grid-template-columns: 120px[^}]*padding: 9px 0[^}]*border-top: 1px solid/.test(css) && /\.shell-field-label \{[^}]*var\(--text-3\)[^}]*font-size: 12px/.test(css), null);
  ok("its css on a phone: the row wraps, tags under the title, Fields stays two columns", /max-width: 899px[^@]*\.shell-head \{ flex-wrap: wrap[^@]*\.shell-head-tags \{ flex-basis: 100%[^@]*\.shell-field \{ grid-template-columns: \d+px minmax/.test(css), null);
  ok("host.html loads head.js before compose.js", (function (x) { return x.indexOf("/head.js") > 0 && x.indexOf("/head.js") < x.indexOf("/compose.js") })(fs.readFileSync(path.join(__dirname, "../ui/host.html"), "utf8")), null);
  console.log(fails ? fails + " failed" : "record head all passed"); process.exit(fails ? 1 : 0);
})();
