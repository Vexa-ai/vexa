// node brain/packages/shell/tests/record_mock_test.js · the record page: the Facts box (ONE card, a column per group, links, pills,
// faces; aside facts to Fields), the record body (main plus a 300 px aside, stacking when its page is narrow; a page with no aside
// unchanged), Sources as numbered rows with a freshness dot. Test data only, all of it invented.
const fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
require("./compiled.js");
const C = require("../ui/compose.js"), H = require("../ui/head.js");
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
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t }) };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const tools = { avatar: (n, url, sq, size) => { const a = El("span"); a.className = "shell-avatar-x" + (sq ? " shell-avatar-sq" : ""); a.setAttribute("data-size", size); return a },
  href: (to) => /^[0-9a-f-]{36}$/.test(to) ? "/?o=" + to : /^https:\/\//.test(to) ? to : null,
  refPress: (d, label, target, intent) => { const b = El("button"); b.textContent = label; return b }, words: { record_facts: "Facts", record_fields: "Fields" } };

// 1 · the Facts box: one card, a column per group in first-seen order, no group one unnamed column
const ID = "11111111-2222-3333-4444-555555555555", evil = "<img src=x onerror=alert(1)>";
const h = H.head(doc, { title: "Example Ltd", sub: "Sampletown", facts: [
  { label: "Industry", value: "Gardening", group: "Company", pill: "on" },
  { label: "Deal", value: "Example pilot", group: "Deal", to: ID, pill: true },
  { label: "Country", value: "Exampleland", group: "Company" },
  { label: "Owner", value: "Tom", group: "Deal", image: "https://example.test/a.png", image_shape: "round" },
  { label: "Last met", value: "3 Dec", group: "Activity" },
  { label: "Website", value: "example.com", group: "Company", to: "javascript:alert(1)" },
  { label: "Note", value: evil, aside: "on" }, { label: "Empty", value: "", group: "Company" } ] }, tools);
const box = find(h, "shell-facts"), cols = box ? box.children : [];
ok("ONE card, three columns, in first-seen order", box && all(h, "shell-facts").length === 1 && cols.length === 3 && box.cls.has("shell-facts-3")
  && cols.map((c) => find(c, "shell-facts-head").textContent).join() === "Company,Deal,Activity", cols.map((c) => c.textContent));
ok("each column: a heading over a dl of dt label / dd value", cols.every((c) => c.children[0].tagName === "h2" && c.children[1].tagName === "dl")
  && all(cols[0], "shell-fact").length === 3 && find(cols[0], "shell-fact-label").tagName === "dt" && find(cols[0], "shell-fact-value").tagName === "dd", null);
ok("an empty value is left out", !cols[0].textContent.includes("Empty"), null);
const deal = all(cols[1], "shell-fact")[0];
ok("a value with to is a link (safe address), in a pill when marked pill", find(deal, "shell-fact-pill") && find(deal, "shell-fact-link").getAttribute("href") === "/?o=" + ID, deal && deal.textContent);
ok("an unsafe to draws no link, only text", all(h, "shell-fact-link").length === 1 && find(all(cols[0], "shell-fact")[2], "shell-fact-text").textContent === "example.com", null);
ok("an image: an 18 px face before the value", find(all(cols[1], "shell-fact")[1], "shell-avatar-x").getAttribute("data-size") === "18", null);
ok("pill on its own: no link", find(all(cols[0], "shell-fact")[0], "shell-fact-pill") && !find(all(cols[0], "shell-fact")[0], "shell-fact-link"), null);
ok("aside facts go to Fields (dl.shell-fields, the 120 px column), as text", find(h, "shell-fields").tagName === "dl" && find(h, "shell-fields").getAttribute("aria-label") === "Fields"
  && find(find(h, "shell-fields"), "shell-field-value").textContent === evil && !box.textContent.includes(evil) && htmlSet === 0, null);
const one = H.head(doc, { title: "x", facts: [{ label: "A", value: "1" }, { label: "B", value: "2" }] }, tools);
ok("no group: one unnamed column, no heading", find(one, "shell-facts").children.length === 1 && !find(one, "shell-facts-head") && !find(one, "shell-fields"), null);
const tg = H.head(doc, { title: "x", chips: [{ label: "Customer", ref: "t1" }, { label: "Pilot" }], facts: [{ label: "Space", value: "Pilots", dot: "on" }] }, tools);
ok("a chip with no ref is a plain tag, beside the view presses", all(tg, "shell-head-tag").length === 1 && find(tg, "shell-head-tag").textContent === "Pilot" && find(tg, "shell-head-tags").children.length === 2, null);
ok("dot: a small dot before the value", find(find(tg, "shell-fact"), "shell-fact-dot"), null);
ok("no aside facts: no Fields", !find(H.head(doc, { title: "x", facts: [{ label: "A", value: "1", group: "G" }] }, tools), "shell-fields"), null);

// 2 · Sources: numbered rows, title over “Kind · Public/Private”, a freshness dot with its tip
const S = C.sources(doc, [{ name: "Annual report", href: "https://example.test/r", kind: "Site", tier: "public", stale: false },
  { name: evil, kind: "Call", tier: "private", stale: true, overdue: 12 }, { name: "Old note", stale: true }], {});
const rows = all(S, "shell-source");
ok("an ol of numbered rows", S.tagName === "ol" && rows.length === 3 && rows.map((r) => find(r, "shell-source-n").textContent).join() === "1,2,3", null);
ok("the title is a link when it has an address, over “Kind · Public”", find(rows[0], "shell-source-name").tagName === "a" && find(rows[0], "shell-source-name").getAttribute("href") === "https://example.test/r"
  && /^Site · \S+/.test(find(rows[0], "shell-source-meta").textContent), find(rows[0], "shell-source-meta").textContent);
ok("fresh: the good dot; overdue: the warn dot with “12 days overdue…”", find(rows[0], "shell-source-fresh") && find(rows[1], "shell-source-due")
  && /^12 days overdue/.test(find(rows[1], "shell-source-due").getAttribute("title")), find(rows[1], "shell-source-due") && find(rows[1], "shell-source-due").getAttribute("title"));
ok("stale with no count: the Shell's Stale word, no number", find(rows[2], "shell-source-due") && !/\d/.test(find(rows[2], "shell-source-due").getAttribute("title")), null);
ok("untrusted title as text", find(rows[1], "shell-source-name").textContent === evil && htmlSet === 0, null);

// 2b · the real link filters (compose.js linkOf, hereOf): the attacks give no address
const rec = (id) => "/?o=" + id.toLowerCase();
["/\\evil.test", "/\t/evil.test", "//evil.test", "javascript:x", "HTTPS://x", "?x", "/path", "#anchor", "https://a b", "https://x\\y", " ", "", null].forEach((h) =>
  ok("linkOf refuses " + JSON.stringify(h), C.linkOf(h, rec) === null, C.linkOf(h, rec)));
ok("linkOf: a record id goes to its record, an https page passes", C.linkOf(ID, rec) === "/?o=" + ID && C.linkOf(" https://ok.test/a?b=1#c ", rec) === "https://ok.test/a?b=1#c", null);
["/\\evil.test", "/\t/evil.test", "//evil.test", "javascript:x", "HTTPS://x", "/a b", "/a\\b", "https://ok.test"].forEach((h) =>
  ok("hereOf refuses " + JSON.stringify(h), C.hereOf(h) === null, C.hereOf(h)));
ok("hereOf keeps this site's ?query and /path (tab links, sort links)", C.hereOf("?p=dev&t=2") === "?p=dev&t=2" && C.hereOf("/?o=" + ID) === "/?o=" + ID && C.hereOf("/") === "/", null);

// 3 · the contract and the record body, through the compiled Shell
const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const pf = K.components.page.props.facts, sf = K.components.sources.props.items;
ok("contract: Page.facts names group, to, pill, image, image_shape, aside", ["label", "value", "group", "to", "pill", "dot", "image", "image_shape", "aside", "as"].every((f) => pf.fields.indexOf(f) >= 0) && pf.text === true, pf);
ok("contract: Sources.items names href, kind, overdue", ["name", "tier", "stale", "space", "href", "kind", "overdue"].every((f) => sf.fields.indexOf(f) >= 0), sf);
const page = { c: "page", p: { title: "Example Ltd", facts: [{ label: "Industry", value: "Gardening", group: "Company", pill: "on" },
  { label: "Last met", value: "2026-12-03T10:15:00Z", group: "Activity", as: "date" }, { label: "Headcount", value: "1234", group: "Company", as: "count" }, { label: "Extra", value: "x", aside: "on" }] } };
const people = { c: "section", p: { title: "People", side: "on" }, kids: [{ c: "kv", p: { rows: [{ label: "Priya", value: "CEO" }] } }] };
const lead = { c: "section", p: { title: "Sources" }, kids: [{ c: "sources", p: { items: [{ name: "Report", kind: "Site", tier: "public", stale: "true", overdue: "3" }] } }] };
const comp = (kids) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Example Ltd" }, kids: kids } });
(async function () {
  try {
    const bad = C.check(comp([page, lead, people]), K);
    ok("check: a record page with grouped facts passes", bad.length === 0, bad);
    const d = await C.draw(doc, comp([page, lead, people]), K, { ask: async () => ({}) }, "c1");
    const fr = d.el && (d.el.cls.has("shell-frame") ? d.el : find(d.el, "shell-frame"));
    ok("a frame holding a Page is a record page", fr && fr.cls.has("shell-record") && !fr.cls.has("shell-solo"), fr && fr.className);
    const top = fr && find(fr, "shell-record-top");
    ok("its head and Facts box sit over both columns, not in main", top && top.parentNode === fr && !find(find(fr, "shell-main"), "shell-facts"), null);
    ok("a side section goes to the aside", find(find(fr, "shell-rail"), "shell-section") && find(find(fr, "shell-rail"), "shell-section").textContent.indexOf("People") === 0, null);
    ok("its Fields join the aside", find(find(fr, "shell-rail"), "shell-fields"), null);
    ok("sources drawn as numbered rows with the overdue tip", /^3 days overdue/.test(find(fr, "shell-source-due").getAttribute("title")), d.refusals);
    const fv = all(fr, "shell-fact").map((x) => find(x, "shell-fact-value").textContent);
    ok("as date: said as a day, never the raw time; as count: 1,234", fv.indexOf("1,234") >= 0 && !fv.some((v) => /T10:15/.test(v)) && fv.some((v) => /3 Dec/.test(v)), fv);
    const d2 = await C.draw(doc, comp([lead]), K, { ask: async () => ({}) }, "c1");
    const f2 = d2.el && (d2.el.cls.has("shell-frame") ? d2.el : find(d2.el, "shell-frame"));
    ok("a page with no Page and no aside is unchanged: one column, no record class", f2 && !f2.cls.has("shell-record") && f2.cls.has("shell-solo"), f2 && f2.className);

    // 3b · Page.facts to and Sources href through the REAL filters, drawn by C.draw (no faked tools.href)
    const BAD = ["/\\evil.test", "/\t/evil.test", "//evil.test", "javascript:x", "HTTPS://x", "?x", "/path", "#anchor", "https://a b", "https://x\\@evil.test"];
    const facts3 = BAD.map((to, i) => ({ label: "L" + i, value: "v" + i, group: "G", to: to })).concat([{ label: "Rec", value: "rec", group: "G", to: ID }, { label: "Web", value: "web", group: "G", to: "https://ok.test/a" },
      { label: "Website", value: "site", aside: "on", to: "https://ok.test/c", pill: "on" }, { label: "Bad", value: "bad", aside: "on", to: "/\\evil.test" }]);
    const srcs3 = BAD.map((h, i) => ({ name: "s" + i, href: h })).concat([{ name: "rec", href: ID }, { name: "web", href: "https://ok.test/b" }]);
    const d3 = await C.draw(doc, comp([{ c: "page", p: { title: "X", facts: facts3 } }, { c: "section", p: { title: "Sources" }, kids: [{ c: "sources", p: { items: srcs3 } }] }]), K, { ask: async () => ({}) }, "c1");
    const anchors = (e, out = []) => { if (e && e.tagName === "a") out.push(e); ((e && e.children) || []).forEach((x) => anchors(x, out)); return out };
    const as3 = anchors(d3.el).filter((a) => a.cls.has("shell-fact-link") || a.cls.has("shell-source-name"));
    ok("drawn: no fact or source link for “/\\evil.test”, “/\t/evil.test”, “//evil.test”, javascript:, HTTPS://, ?x, /path, #anchor",
      as3.length === 5 && as3.every((a) => a.attrs.href === "/?o=" + ID || /^https:\/\/ok\.test\//.test(a.attrs.href)), as3.map((a) => a.attrs.href));
    ok("drawn: the https links carry rel=noopener noreferrer, the record links go to the record",
      as3.filter((a) => /^https:/.test(a.attrs.href)).every((a) => a.attrs.rel === "noopener noreferrer") && as3.filter((a) => a.attrs.href === "/?o=" + ID).length === 2, as3.map((a) => a.attrs));
    const fl3 = find(d3.el, "shell-fields"), fa3 = fl3 ? anchors(fl3) : [];
    ok("aside facts (Fields) draw values as the box does: the strict link, pill; a refused to is plain text", fa3.length === 1 && fa3[0].attrs.href === "https://ok.test/c"
      && fa3[0].attrs.rel === "noopener noreferrer" && find(fl3, "shell-fact-pill") && all(fl3, "shell-fact-text").length === 1, fa3.map((a) => a.attrs));
    const h1s = (e, out = []) => { if (e && e.tagName === "h1") out.push(e); ((e && e.children) || []).forEach((x) => h1s(x, out)); return out };
    ok("a record page shows its name once: one h1 (the Page's), the frame draws none", h1s(d.el).length === 1 && h1s(d.el)[0].cls.has("shell-page-title")
      && h1s(d3.el).length === 1, [h1s(d.el).map((x) => x.className), h1s(d3.el).length]);
    ok("a frame with no Page keeps its own h1", h1s(d2.el).length === 1 && h1s(d2.el)[0].cls.has("shell-title"), h1s(d2.el).map((x) => x.className));
    ok("drawn: the refused ones are plain text", all(d3.el, "shell-fact-text").length >= BAD.length && all(d3.el, "shell-source-name").filter((x) => x.tagName === "span").length === BAD.length, null);
  } catch (e) { ok("draw ran", false, String(e && e.stack || e)) }

  // 4 · the look: palette tokens only, no tinted fills, sizes and breakpoints
  const css = require("./source.js").css(/shell-(record|facts?|fields?|source|head-tag)\b/);
  ok("css: no colour of its own, no tint fill", css.length > 500 && !/#[0-9a-f]{3,8}\b|rgba?\(|-tint\)/i.test(css), null);
  ok("css: Facts box one card, 12 px 600 heading, 13 px rows 5px 12px gap, stacks when its own box is under 560 px", /\.shell-facts \{[^}]*border: 1px solid var\(--border\)/.test(css)
    && /\.shell-facts-head \{[^}]*font-size: 12px; font-weight: 600/.test(css) && /\.shell-facts-list \{[^}]*gap: 5px 12px[^}]*font-size: 13px/.test(css) && /@container shell-record \(max-width: 559px\) \{\s*\.shell-facts \{ grid-template-columns: minmax\(0, 1fr\)/.test(css), null);
  ok("css: pills 20 px outline, links the link colour", /\.shell-fact-pill \{[^}]*height: 20px[^}]*border: 1px solid/.test(css) && /\.shell-fact-link \{ color: var\(--info-text\)/.test(css), null);
  ok("css: body 300 px aside, 40 px gap, two columns once its page is 760 px", /--shell-rail: 300px/.test(css) && /@container shell-page \(min-width: 760px\) \{[^@]*column-gap: 40px/.test(css), null);
  ok("css: dots good and warn", /\.shell-source-fresh \{ background: var\(--success\)/.test(css) && /\.shell-source-due \{ background: var\(--warning\)/.test(css), null);
  const src = fs.readFileSync(path.join(__dirname, "../ui/head.js"), "utf8") + fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8").split("function sources(")[1].split("function listRef(")[0];
  ok("head.js and sources(): no innerHTML, no words of their own", !/innerHTML/.test(src) && !/textContent\s*=\s*["']/.test(src) && !/"(Company|Deal|Activity|Fields|Facts)"|days overdue/.test(src), null);
  ok("no type-name branches in head.js", !/["'](Company|Person|Deal|Space)["']/.test(fs.readFileSync(path.join(__dirname, "../ui/head.js"), "utf8")), null);
  ok("Shell names its version", /"Shell", "(1\.99\.\d+|[2-9]\.\d+\.\d+)"/.test(require("./source.js").source), null);
  console.log(fails ? fails + " failed" : "record mock all passed"); process.exit(fails ? 1 : 0);
})();
