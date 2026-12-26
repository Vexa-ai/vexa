// node brain/packages/shell/tests/record_prose_test.js · record prose with cites and numbered Sources: Prose's links and [n] citations
// by cited source id (read back as the reader, never Sources row positions), its fail-closed Public/Private chip, the stale line and
// struck citation; Sources' heading, rows anchored #src-<id>, “Kind · Public|Private”, the fresh/stale dot worked out from seen_at and
// interval (seconds); the safety of links; empty states. Test data only, all of it invented.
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
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t, nodeType: 3 }) };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e && e.cls && e.cls.has(c)) out.push(e); ((e && e.children) || []).forEach((x) => all(x, c, out)); return out };
const anchors = (e, out = []) => { if (e && e.tagName === "a") out.push(e); ((e && e.children) || []).forEach((x) => anchors(x, out)); return out };

const NOW = Date.parse("2026-12-13T15:00:00Z"), ID = "11111111-2222-3333-4444-555555555555", ID2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", evil = "<img src=x onerror=alert(1)>";
// four sources: the team page seen 14 Oct, interval 30 days, is stale (due 13 Nov); the rest fresh
const D30 = 30 * 86400;
const SRC = [{ kind: "Site", name: "example.com team page", tier: "public", seen_at: "2026-10-14", interval: D30, href: "https://example.com/team" },
  { kind: "Profile", name: "Public profile", tier: "public", seen_at: "2026-12-10", interval: D30 },
  { kind: "Call", name: "First call", tier: "private", seen_at: "2026-12-11T10:00:00Z", interval: D30, href: "/?o=" + ID },
  { kind: "Email", name: "Example quote", seen_at: "2026-12-10", interval: 7 * 86400 }];
const to = { href: (h) => C.linkOf(h, (id) => "/?o=" + id.toLowerCase()), cite: (k) => "#r" + k };

// 1 · Sources: heading, numbered rows #r<n>, “Kind · Public|Private”, dots from seen_at + interval
const ol = C.sources(doc, SRC, {}, NOW), rows = all(ol, "shell-source");
ok("sources: an ol of numbered rows, anchored by source id only (#src-<id>), never by n", ol.tagName === "ol" && rows.length === 4 && rows.map((r) => find(r, "shell-source-n").textContent).join() === "1,2,3,4"
  && rows.every((r) => r.getAttribute("id") === null || !/^r\d/.test(r.getAttribute("id"))), rows.map((r) => r.attrs));
const anc = {}, twoA = C.sources(doc, [{ id: ID, name: "a" }, { id: ID2, name: "b" }], {}, NOW, anc), twoB = C.sources(doc, [{ id: ID2, name: "b again" }, { id: ID, name: "a again" }, { name: "no id" }], {}, NOW, anc);
const ids2 = all(twoA, "shell-source").concat(all(twoB, "shell-source")).map((r) => r.getAttribute("id")).filter(Boolean);
ok("anchors: two Sources parts on one page: each id anchored once (#src-<id>), unique", ids2.length === 2 && new Set(ids2).size === 2 && ids2.join() === "src-" + ID + ",src-" + ID2, ids2);
ok("sources: the title in its first line (s1), over “Kind · Public|Private” (s2)", find(rows[0], "shell-source-s1") && find(find(rows[0], "shell-source-s1"), "shell-source-name").textContent === "example.com team page"
  && find(rows[0], "shell-source-meta").textContent === "Site · Public" && find(rows[2], "shell-source-meta").textContent === "Call · Private", rows.map((r) => find(r, "shell-source-meta").textContent));
ok("sources: untiered is Private", find(rows[3], "shell-source-meta").textContent === "Email · Private", find(rows[3], "shell-source-meta").textContent);
ok("sources: stale = now past seen_at + interval (14 Oct + 30 d → 13 Nov): warn dot, row marked", find(rows[0], "shell-source-due") && rows[0].cls.has("shell-source-stale")
  && [1, 2, 3].every((i) => find(rows[i], "shell-source-fresh")), rows.map((r) => r.className));
const t0 = find(rows[0], "shell-source-due").getAttribute("title"), t1 = find(rows[1], "shell-source-fresh").getAttribute("title");
ok("sources: the stale tip says how overdue, last read and due again", /^30 days overdue\. Last read 14 Oct, due again 13 Nov\./.test(t0), t0);
ok("sources: the fresh tip says read and due again", t1 === "Up to date. Read 10 Dec, due again 9 Jan 2027.", t1);
ok("sources: stale only once now is past seen_at + interval (to the second)", find(C.sources(doc, [{ name: "x", seen_at: "2026-12-10T15:00:01Z", interval: 3 * 86400 }], {}, NOW), "shell-source-fresh")
  && find(C.sources(doc, [{ name: "x", seen_at: "2026-12-10T14:59:59Z", interval: 3 * 86400 }], {}, NOW), "shell-source-due")
  && find(C.sources(doc, [{ name: "x", seen_at: "2026-12-10T14:59:59Z", interval: 3 * 86400 }], {}, NOW), "shell-source-due").getAttribute("title").indexOf("1 days overdue") === 0, null);
ok("sources: interval 0 or missing: never stale, even when the record says stale", [0, "0", undefined, ""].every((iv) => { const e = C.sources(doc, [{ name: "x", seen_at: "2000-01-01", interval: iv, stale: true }], {}, NOW);
  return find(e, "shell-source-fresh") && !find(e, "shell-source-due") }) && C.srcState({ seen_at: "2000-01-01", interval: 0 }, NOW).stale === false, null);
ok("sources: the old read/every fields are no longer read", find(C.sources(doc, [{ name: "x", read: "2000-01-01", every: 1 }], {}, NOW), "shell-source-dot") === null, null);
ok("sources: no seen_at: as stale says (old behaviour), and no dot when unsaid", find(C.sources(doc, [{ name: "x", stale: true, overdue: 4 }], {}, NOW), "shell-source-due").getAttribute("title").indexOf("4 days overdue") === 0
  && !find(C.sources(doc, [{ name: "x" }], {}, NOW), "shell-source-dot"), null);
ok("sources: heading “Sources · 1 stale”; all fresh “Sources · n”", C.sourcesHead(doc, SRC, {}, NOW).textContent === "Sources · 1 stale"
  && C.sourcesHead(doc, SRC.slice(1), {}, NOW).textContent === "Sources · 3", C.sourcesHead(doc, SRC, {}, NOW).textContent);
ok("sources: empty: an empty list, “Sources · 0”", C.sources(doc, [], {}, NOW).children.length === 0 && C.sourcesHead(doc, [], {}, NOW).textContent === "Sources · 0", null);
const evS = C.sources(doc, [{ name: evil, kind: evil }], {}, NOW);
ok("sources: untrusted title and kind as text", find(evS, "shell-source-name").textContent === evil && find(evS, "shell-source-meta").textContent.indexOf(evil) === 0 && htmlSet === 0, null);

// 2 · Prose: lead and sections. ^n cites cites[n-1] (source ids); got is what each id read back as the reader gave
const S = ["a0000000-0000-4000-8000-000000000001", "a0000000-0000-4000-8000-000000000002", "a0000000-0000-4000-8000-000000000003", "a0000000-0000-4000-8000-000000000004"];
const GOT = {}; S.forEach((id, i) => { GOT[id] = SRC[i] });
const toI = { href: to.href, cite: (id) => "#src-" + id };
const lead = C.prose(doc, { text: "Decides for [Example Ltd](" + ID + "): CEO.^1 Before, gardener at Sample GmbH.^2", cites: [S[0], S[1]] }, GOT, toI, {}, NOW);
const la = anchors(lead);
ok("prose lead: a div, a paragraph, no head and no chip", lead.tagName === "div" && find(lead, "shell-rprose-text").tagName === "p" && !find(lead, "shell-rprose-head") && !find(lead, "shell-rprose-vis"), null);
ok("prose: [label](<record id>) a link to the record", la[0].textContent === "Example Ltd" && la[0].attrs.href === "/?o=" + ID && la[0].cls.has("shell-rprose-link"), la.map((a) => a.attrs));
ok("prose: ^n a [n] link to its cited id's anchor, never #r<n>", la[1].textContent === "[1]" && la[1].attrs.href === "#src-" + S[0] && la[2].textContent === "[2]" && la[2].attrs.href === "#src-" + S[1] && la[1].cls.has("shell-cite"), la.map((a) => a.attrs));
ok("aria-label: each [n] link names its source (ShellWords)", la[1].attrs["aria-label"] === "Source 1: example.com team page" && la[2].attrs["aria-label"] === "Source 2: Public profile", la.map((a) => a.attrs["aria-label"]));
ok("prose: the words around read whole", lead.textContent.indexOf("Decides for Example Ltd: CEO.[1] Before, gardener at Sample GmbH.[2]") >= 0, lead.textContent);
ok("prose: a stale cite is struck (shell-cite-stale), a fresh one not", la[1].cls.has("shell-cite-stale") && !la[2].cls.has("shell-cite-stale"), null);
ok("prose lead: the ⚠ line names the stale source by its id's name and when it was due", find(lead, "shell-rprose-stale").textContent === "⚠ Source 1, example.com team page (Site), was due again 13 Nov and wasn’t re-read. What it says here is no longer taken as true."
  && find(lead, "shell-rprose-stale-one").getAttribute("data-source") === S[0] && lead.children[0] === find(lead, "shell-rprose-stale"), find(lead, "shell-rprose-stale") && find(lead, "shell-rprose-stale").textContent);
const sec = (text, cites, got) => C.prose(doc, { title: "What they want", text: text, cites: cites }, got || GOT, toI, {}, NOW), vis = (e) => find(e, "shell-rprose-vis");
const s1 = sec("A catalogue of seeds.^1 First buyer [Northgate Data](" + ID2 + ").^1", [S[2]]);
ok("prose section: a section, title then chip", s1.tagName === "section" && find(s1, "shell-rprose-head").textContent === "What they want Private" && find(s1, "shell-rprose-title").textContent === "What they want", find(s1, "shell-rprose-head").textContent);
ok("chip: a private source cited → Private (priv look)", vis(s1).textContent === "Private" && vis(s1).cls.has("shell-rprose-priv"), null);
ok("chip: all cited public, count matches → Public", vis(sec("x.^2 y.^1", [S[0], S[1]])).textContent === "Public" && !vis(sec("x.^2 y.^1", [S[0], S[1]])).cls.has("shell-rprose-priv"), null);
ok("chip: one public and one untiered → Private", vis(sec("x.^1 y.^2", [S[1], S[3]])).textContent === "Private", null);
ok("chip: missing cites (none given) → Private, cites plain", vis(sec("x.^1", undefined)).textContent === "Private" && vis(sec("x.^1", [])).textContent === "Private"
  && anchors(sec("x.^1", undefined)).length === 0, null);
ok("chip: no ^n in the text → Private", vis(sec("No source here.", [S[0]])).textContent === "Private", null);
ok("chip: count mismatch (2 cites, highest ^1) → Private", vis(sec("x.^1", [S[0], S[1]])).textContent === "Private", null);
ok("chip: count mismatch (1 cite, highest ^2) → Private, [2] plain", vis(sec("x.^1 y.^2", [S[0]])).textContent === "Private"
  && all(sec("x.^1 y.^2", [S[0]]), "shell-cite")[1].tagName === "span", null);
// a hidden middle source: the reader can't see S[1]; with row positions the later numbers would shift onto other rows
const HID = Object.assign({}, GOT); delete HID[S[1]];
const hm = sec("a.^1 b.^2 c.^3", [S[0], S[1], S[2]], HID);
const hm2 = C.prose(doc, { title: "T", text: "a.^1 b.^2 c.^3", cites: [S[1], S[0], S[2]] }, Object.assign({}, GOT, { [S[1]]: undefined }), toI, {}, NOW);
const hmc = all(hm2, "shell-cite");
ok("hidden middle source: Private, never Public", vis(hm).textContent === "Private" && vis(C.prose(doc, { title: "T", text: "a.^1 b.^2 c.^3", cites: [S[0], S[1], S[1]] }, HID, toI, {}, NOW)).textContent === "Private", null);
const hid3 = C.prose(doc, { title: "T", text: "a.^1 b.^2 c.^3", cites: [S[0], S[1], S[2]] }, HID, toI, {}, NOW), hc = all(hid3, "shell-cite");
ok("hidden middle source: [3] still points at its own id (no shift), [2] plain", hc[0].attrs.href === "#src-" + S[0] && hc[1].tagName === "span" && !hc[1].attrs.href && hc[2].attrs.href === "#src-" + S[2]
  && hc[2].attrs["aria-label"] === "Source 3: First call" && vis(hid3).textContent === "Private", hc.map((c) => c.attrs));
ok("hidden first source: later cites keep their own ids", hmc[0].tagName === "span" && hmc[1].attrs.href === "#src-" + S[0] && hmc[2].attrs.href === "#src-" + S[2], hmc.map((c) => c.attrs));
ok("prose section with no stale cite: no ⚠ line", !find(s1, "shell-rprose-stale"), null);
const G2 = Object.assign({}, GOT, { [S[3]]: Object.assign({}, SRC[3], { seen_at: "2026-11-01" }) });
const s2 = C.prose(doc, { title: "T", text: "a.^1 b.^2", cites: [S[0], S[3]] }, G2, toI, {}, NOW);
ok("prose: two stale cites named in one line by id, after the title, before the paragraph", all(s2, "shell-rprose-stale-one").map((x) => x.getAttribute("data-source")).join() === S[0] + "," + S[3]
  && /Source 2, Example quote \(Email\), was due again 8 Nov/.test(find(s2, "shell-rprose-stale").textContent) && s2.children[1] === find(s2, "shell-rprose-stale"), find(s2, "shell-rprose-stale").textContent);
ok("stale: interval 0 or missing never stale", !find(C.prose(doc, { text: "a.^1", cites: [S[0]] }, { [S[0]]: { name: "x", tier: "public", seen_at: "2000-01-01", interval: 0 } }, toI, {}, NOW), "shell-rprose-stale")
  && !find(C.prose(doc, { text: "a.^1", cites: [S[0]] }, { [S[0]]: { name: "x", tier: "public", seen_at: "2000-01-01" } }, toI, {}, NOW), "shell-rprose-stale"), null);

// 3 · safety: links only through linkOf, text only
const bad = ["javascript:alert(1)", "//evil.test", "/\\evil.test", "#r1", "?x", "/path", "HTTPS://x", "data:text/html,x"].map((h) => "[l](" + h + ")").join(" ");
const pb = C.prose(doc, { title: evil, text: bad + " " + evil + " [ok](https://ok.test/a)" }, GOT, toI, {}, NOW), pa = anchors(pb);
ok("safety: refused addresses draw plain text, only the https one links, with rel", pa.length === 1 && pa[0].attrs.href === "https://ok.test/a" && pa[0].attrs.rel === "noopener noreferrer"
  && all(pb, "shell-rprose-plain").length === 8, pa.map((a) => a.attrs));
ok("safety: untrusted title and text as text, no innerHTML", find(pb, "shell-rprose-title").textContent === evil && pb.textContent.indexOf(evil) >= 0 && htmlSet === 0, null);
ok("safety: a citation's href is only from to.cite, never from the text", anchors(C.prose(doc, { text: "^1", cites: [S[0]] }, GOT, { href: to.href, cite: () => null }, {}, NOW)).length === 0, null);
const evG = C.prose(doc, { text: "^1", cites: [S[0]] }, { [S[0]]: { name: evil, tier: "public" } }, toI, {}, NOW);
ok("safety: a source's name in the aria-label as an attribute, never markup", all(evG, "shell-cite")[0].attrs["aria-label"] === "Source 1: " + evil && htmlSet === 0, null);

// 4 · empty states
ok("empty: no text → nothing (null), with or without a title", C.prose(doc, { text: "" }, GOT, toI) === null && C.prose(doc, { title: "T", text: "  " }, GOT, toI) === null && C.prose(doc, {}, GOT, toI) === null, null);
ok("empty: nothing read back → text still drawn, cites plain", find(C.prose(doc, { text: "a.^1", cites: [S[0]] }, null, toI, {}, NOW), "shell-cite").tagName === "span", null);

// 5 · through the compiled contract: Prose declared, drawn, reads the same page's Sources
const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
ok("contract: prose declares text, title and cites; Sources.items adds seen_at and interval, not read or every", K.components.prose && ["text", "title", "cites"].every((k) => k in K.components.prose.props)
  && ["seen_at", "interval"].every((f) => K.components.sources.props.items.fields.indexOf(f) >= 0)
  && ["read", "every"].every((f) => K.components.sources.props.items.fields.indexOf(f) < 0), K.components.prose);
const items = JSON.parse(JSON.stringify(SRC.map((s, i) => Object.assign({}, s, { href: i < 3 ? S[i] : s.href, seen_at: "2000-01-01", interval: "2592000" }))));
const comp = { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "R" }, kids: [
  { c: "page", p: { title: "R" } },
  { c: "prose", p: { text: "Lead [Example Ltd](" + ID + ").^1", cites: S[0] } },
  { c: "prose", p: { title: "What they want", text: "Summaries.^1", cites: S[1] } },
  { c: "prose", p: { title: "Hidden middle", text: "a.^1 b.^2 c.^3", cites: [S[0], S[2], S[1]].join(" ") } },
  { c: "prose", p: { title: "Failed read", text: "a.^1", cites: S[3] } },
  { c: "prose", p: { title: "Nothing", text: "" } },
  { c: "section", p: { title: "Sources", side: "on" }, kids: [{ c: "sources", p: { items: items } }] },
  { c: "section", p: { title: "More", side: "on" }, kids: [{ c: "sources", p: { items: items.slice(0, 2) } }] }] } };
const node = (id, i) => ({ id, rev: 1, body: JSON.stringify({ kind: "NamedSource", name: SRC[i].name, tier: SRC[i].tier, sort: SRC[i].kind, seen_at: "2026-12-12", interval: 2592000 }) });
const asked = [];
const brain = { ask: async () => ({}), byIds: async (ids) => { asked.push(ids.slice()); const o = {}; ids.forEach((id) => {
  if (id === S[3]) throw new Error("read failed");   // the whole read fails for the page that asks S[3]
  o[id] = id === S[2] ? null : node(id, S.indexOf(id)) }); return o } };   // S[2]: hidden from this reader
const tick = () => new Promise((r) => setTimeout(r, 0));
(async function () {
  try {
    const bad2 = C.check(comp, K);
    ok("check: a page with prose and cites passes", bad2.length === 0, bad2);
    const d = await C.draw(doc, comp, K, brain, "c1"); await tick(); await tick();
    const ps = all(d.el, "shell-rprose");
    ok("drawn: four prose parts; the empty one hidden", ps.length === 4 && all(d.el, "shell-rprose-none").length === 1 && all(d.el, "shell-rprose-none")[0].hidden, ps.length);
    ok("drawn: the cites read back through brain.byIds", asked.length >= 3 && asked.some((x) => x.join() === S[0]), asked);
    const pl = anchors(ps[0]);
    ok("drawn: the record link through the real recordHref, the cite to #src-<id> of the page's Sources", pl[0].attrs.href === "/?o=" + ID && pl[1].attrs.href === "#src-" + S[0]
      && pl[1].attrs["aria-label"] === "Source 1: example.com team page", pl.map((a) => a.attrs));
    ok("drawn: staleness from the read record (seen 12 Dec, 30 d): fresh, no ⚠ line", !pl[1].cls.has("shell-cite-stale") && !find(ps[0], "shell-rprose-stale"), null);
    ok("drawn: a public source read back → Public", find(ps[1], "shell-rprose-vis").textContent === "Public", find(ps[1], "shell-rprose-vis") && find(ps[1], "shell-rprose-vis").textContent);
    const hc = all(ps[2], "shell-cite");
    ok("drawn: a hidden middle source → Private; [3] still its own id", find(ps[2], "shell-rprose-vis").textContent === "Private" && hc[1].tagName === "span" && hc[2].attrs.href === "#src-" + S[1], hc.map((c) => c.attrs));
    ok("drawn: a failed read → Private, cite plain", find(ps[3], "shell-rprose-vis").textContent === "Private" && all(ps[3], "shell-cite")[0].tagName === "span", null);
    const ids = []; (function w(e) { if (e && e.tagName === "li" && e.attrs && e.attrs.id) ids.push(e.attrs.id); ((e && e.children) || []).forEach(w) })(d.el);
    ok("drawn: two Sources parts, anchors unique and keyed by id", ids.length === 3 && new Set(ids).size === 3 && ids.every((x) => /^src-[0-9a-f-]{36}$/.test(x)), ids);
    const box = find(d.el, "shell-sources-box");
    ok("drawn: Sources heading “Sources · 4 stale” over its numbered rows", box && find(box, "shell-sources-head").textContent === "Sources · 4 stale" && all(box, "shell-source").length === 4, box && box.textContent);
    const thrower = { ask: async () => ({}), byIds: () => { throw new Error("boom") } };
    const d2 = await C.draw(doc, { v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "R" }, kids: [{ c: "prose", p: { title: "T", text: "a.^1", cites: S[0] } }] } }, K, thrower, "c2"); await tick(); await tick();
    ok("drawn: a thrown read → Private", find(all(d2.el, "shell-rprose")[0], "shell-rprose-vis").textContent === "Private", null);
  } catch (e) { ok("draw ran", false, String(e && e.stack || e)) }

  // 6 · code and look: no markup, no words or Type names of its own, palette tokens only
  const js = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8"), code = js.slice(js.indexOf("function srcState("), js.indexOf("function listRef("));
  ok("code: no innerHTML, no English words, no Type names", code.length > 1000 && !/innerHTML/.test(code) && !/textContent\s*=\s*["'][A-Za-z]/.test(code)
    && !/"(Sources|Public|Private|stale|Person|Company|Deal|Call|Email)"/.test(code), null);
  const css = require("./source.js").css(/shell-(rprose|cite|source)/);
  ok("css: palette tokens only, the stale line and struck cite in --warning-text", css.length > 500 && !/#[0-9a-f]{3,8}\b|rgba?\(/i.test(css)
    && /\.shell-rprose-stale \{[^}]*color: var\(--warning-text\)/.test(css) && /\.shell-cite-stale \{[^}]*line-through/.test(css), null);
  ok("Shell names its version", /"Shell", "(1\.99\.\d+|[2-9]\.\d+\.\d+)"/.test(require("./source.js").source), null);
  console.log(fails ? fails + " failed" : "record prose all passed"); process.exit(fails ? 1 : 0);
})();
