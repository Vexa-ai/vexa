// node brain/packages/shell/tests/record_aside_test.js · the record page's aside: People (32 px avatar, bold name, muted sub, a record
// link a row), Links (one paragraph of “ · ” links, missing ones muted, sub the tooltip), the private Note (Save writes a NEW record
// About this one), and the aside in the page's declared order. Test data only, all of it invented.
const fs = require("fs"), path = require("path"), { execFileSync } = require("child_process");
const W = require("./compiled.js");
const C = require("../ui/compose.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };
let htmlSet = 0;
function El(tag) { const e = { tagName: tag, children: [], attrs: {}, cls: new Set(), parentNode: null, ls: {}, _t: "", hidden: false, style: {}, disabled: false,
  get className() { return [...this.cls].join(" ") }, set className(v) { this.cls = new Set(String(v).split(/\s+/).filter(Boolean)) },
  get classList() { const s = this; return { add: (c) => s.cls.add(c), remove: (c) => s.cls.delete(c), contains: (c) => s.cls.has(c), toggle: (c, on) => on === false ? s.cls.delete(c) : s.cls.add(c) } },
  get textContent() { return this._t + this.children.map((c) => c.textContent).join("") }, set textContent(v) { this._t = String(v); this.children = [] },
  set innerHTML(v) { htmlSet++ }, get firstChild() { return this.children[0] || null },
  setAttribute(k, v) { this.attrs[k] = String(v) }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null }, removeAttribute(k) { delete this.attrs[k] }, hasAttribute(k) { return k in this.attrs },
  appendChild(c) { if (c.parentNode && c.parentNode.children) c.parentNode.children = c.parentNode.children.filter((x) => x !== c); c.parentNode = this; this.children.push(c); return c },
  insertBefore(c, ref) { this.appendChild(c); const i = this.children.indexOf(ref); if (i >= 0) { this.children.pop(); this.children.splice(i, 0, c) } return c }, remove() {},
  addEventListener(t, f) { this.ls[t] = f }, removeEventListener() {}, focus() {},
  querySelector(sel) { const c = sel.replace(/^\./, ""); return find(this, c, true) }, querySelectorAll() { return [] } }; return e }
const doc = { createElement: El, createTextNode: (t) => ({ textContent: t }) };
function find(e, c, below) { if (!below && e && e.cls && e.cls.has(c)) return e; return ((e && e.children) || []).map((x) => find(x, c)).find(Boolean) || null }
const all = (e, c, out = []) => { if (e.cls && e.cls.has(c)) out.push(e); (e.children || []).forEach((x) => all(x, c, out)); return out };
const anchors = (e, out = []) => { if (e && e.tagName === "a") out.push(e); ((e && e.children) || []).forEach((x) => anchors(x, out)); return out };

const OPEN = path.resolve(__dirname, "../../../installer");
const K = JSON.parse(execFileSync("python3", ["-c", ["import sys, json; sys.path.insert(0, 'pkg/tests')", "from where import PACKAGES, SAMPLES",
  "from pkg.disk import from_disk", "from pkg.compiler import compile_package",
  "v = compile_package(from_disk(PACKAGES, SAMPLES), 'shell')['contracts/composition.v1/components.json']", "print(v.decode() if isinstance(v, bytes) else v)"].join("\n")], { cwd: OPEN, maxBuffer: 64 << 20 }).toString());
const ID = "11111111-2222-3333-4444-555555555555", ID2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", SUBJ = "99999999-8888-7777-6666-555555555555";
const evil = "<img src=x onerror=alert(1)>";
const BAD = ["/\\evil.test", "/\t/evil.test", "//evil.test", "javascript:alert(1)", "HTTPS://x", "?x", "/path", "#anchor", "https://a b", "data:text/html,x"];
const comp = (kids) => ({ v: "composition.v1", reads: {}, page: { c: "frame", p: { title: "Ana Example" }, kids: kids } });
const page = { c: "page", p: { title: "Ana Example", facts: [{ label: "Company", value: "Example Ltd", group: "Contact" }, { label: "Extra", value: "x", aside: "on" }] } };
const people = (items) => ({ c: "people", p: { title: "Also at Example Ltd", items: items } });
const links = (title, items) => ({ c: "links", p: { title: title, items: items } });
const note = (p) => ({ c: "note", p: Object.assign({ write: "Note" }, p) });
const main = { c: "section", p: { title: "What they want" }, kids: [{ c: "text", p: { value: "Seed catalogue." } }] };
const brainOf = (log) => ({ ask: async () => ({}), write: async (ops) => { log.push(ops); return { ok: true } } });
const frameOf = (d) => d.el && (d.el.cls.has("shell-frame") ? d.el : find(d.el, "shell-frame"));

(async function () {
  try {
    // 0 · the contract: the props of each part
    const cp = K.components;
    ok("contract: people(title, items: name, sub, to, image)", cp.people && cp.people.props.title && ["name", "sub", "to", "image"].every((f) => cp.people.props.items.fields.indexOf(f) >= 0), cp.people);
    ok("contract: links(title, items: name, to, sub, missing)", cp.links && ["name", "to", "sub", "missing"].every((f) => cp.links.props.items.fields.indexOf(f) >= 0), cp.links);
    ok("contract: note(note, at, write)", cp.note && cp.note.props.note && cp.note.props.at && cp.note.props.write, cp.note);
    ok("words: Only you a label, its sub and Add a note… sentences", W.LABELS.note_only === "Only you" && W.WORDS.sentences.note_sub === "nobody else sees this" && W.WORDS.sentences.note_add === "Add a note…", null);

    const P = [{ name: "Cleo Sample", sub: "Design, Example Ltd", to: ID }, { name: "Ben Sample", sub: "Gardener", to: ID2, image: "https://example.test/l.png" }, { name: evil, sub: evil, to: "javascript:alert(1)" }];
    const L = [{ name: "Example Ltd", to: ID, sub: "Their company" }, { name: "Seed catalogue", to: "https://ok.test/w", sub: "What they asked" }, { name: "Hazel Circle", sub: "No article yet", missing: "on" }];
    const kids = [page, main, people(P), links("Wiki", L), note({ note: "Likes blue labels.", at: "2026-12-03T10:00:00Z" }), { c: "sources", p: { items: [{ name: "Team page", tier: "public" }] } }];
    ok("check: a record page with people, links and note passes", C.check(comp(kids), K).length === 0, C.check(comp(kids), K));
    const log = [], d = await C.draw(doc, comp(kids), K, brainOf(log), SUBJ), fr = frameOf(d), rail = find(fr, "shell-rail");
    ok("people, links and note go to the aside, not main", rail && find(rail, "shell-aside-people") && find(rail, "shell-aside-links") && find(rail, "shell-note") && !find(find(fr, "shell-main"), "shell-aside"), null);

    // 1 · People
    const pe = find(rail, "shell-aside-people"), rows = all(pe, "shell-person-row");
    ok("people: heading “Also at Example Ltd · 3”", find(pe, "shell-aside-label").textContent === "Also at Example Ltd · 3", find(pe, "shell-aside-label").textContent);
    ok("people: a box of rows, one each", find(pe, "shell-aside-box") && rows.length === 3, rows.length);
    ok("people: each row a record link", rows[0].tagName === "a" && rows[0].attrs.href === "/?o=" + ID && rows[1].attrs.href === "/?o=" + ID2, rows.map((r) => r.attrs.href));
    const av = all(pe, "shell-avatar-x");
    ok("people: a 32 px round avatar, initials when no image", av.length === 3 && /width:32px;height:32px/.test(av[0].attrs.style) && !/border-radius/.test(av[0].attrs.style) && av[0].textContent === "CS", av.map((a) => a.attrs.style));
    ok("people: an image when given", find(av[1], "") === null && av[1].children.some((c) => c.tagName === "img" && c.src === "https://example.test/l.png"), av[1].children.map((c) => c.tagName));
    ok("people: bold name over a muted sub", find(rows[0], "shell-person-name").tagName === "b" && find(rows[0], "shell-person-name").textContent === "Cleo Sample" && find(rows[0], "shell-person-sub").textContent === "Design, Example Ltd", null);
    ok("people: an unsafe to is no link, its text plain", rows[2].tagName === "div" && find(rows[2], "shell-person-name").textContent === evil && htmlSet === 0, rows[2].tagName);

    // 2 · Links
    const li = find(rail, "shell-aside-links"), its = all(li, "shell-link-item");
    ok("links: heading “Wiki”, then one paragraph", find(li, "shell-aside-label").textContent === "Wiki" && find(li, "shell-aside-links-row").tagName === "p" && its.length === 3, null);
    ok("links: record and https links, https with rel noopener", its[0].attrs.href === "/?o=" + ID && its[1].attrs.href === "https://ok.test/w" && its[1].attrs.rel === "noopener noreferrer", its.map((a) => a.attrs));
    ok("links: sub is the tooltip", its[0].attrs.title === "Their company" && its[2].attrs.title === "No article yet", null);
    ok("links: a missing one muted, not a link", its[2].tagName === "span" && its[2].cls.has("shell-link-miss") && its[2].textContent === "Hazel Circle", null);

    // 3 · the safety of links: every attack through the REAL linkOf, people and links alike
    const d3 = await C.draw(doc, comp([page, main, people(BAD.map((to, i) => ({ name: "p" + i, to }))), links("Part of", BAD.map((to, i) => ({ name: "l" + i, to })).concat([{ name: "miss", to: ID, missing: "on" }]))]), K, brainOf([]), SUBJ);
    ok("safety: the attack page draws", !!frameOf(d3), d3.refusals);
    const a3 = anchors(frameOf(d3)).filter((a) => a.cls.has("shell-person-row") || a.cls.has("shell-link-item"));
    ok("safety: no link for " + BAD.length + " attacks, nor for a missing one with an id", a3.length === 0, a3.map((a) => a.attrs.href));
    ok("safety: all drawn as plain text", all(frameOf(d3), "shell-person-row").length === BAD.length && all(frameOf(d3), "shell-link-miss").length === BAD.length + 1 && htmlSet === 0, null);

    // 4 · the Note
    const no = find(rail, "shell-note");
    ok("note: “Only you” and a muted “nobody else sees this”", find(no, "shell-note-label").textContent === "Only you" && find(no, "shell-note-sub").textContent === "nobody else sees this", null);
    const nt = find(no, "shell-note-text");
    ok("note: the note as a paragraph, its date the tooltip", nt && nt.tagName === "p" && nt.textContent === "Likes blue labels." && /3 Dec/.test(nt.attrs.title) && !find(no, "shell-note-add"), nt && nt.attrs);
    ok("note: its form hidden until pressed", find(no, "shell-note-form").hidden === true, null);
    nt.ls.click();
    const ta = find(no, "shell-note-input"), [cancel, save] = all(find(no, "shell-note-form"), "shell-ref-move");
    ok("note: a press opens a textarea with Cancel and Save", find(no, "shell-note-form").hidden === false && ta.tagName === "textarea" && cancel.textContent === "Cancel" && save.textContent === "Save" && nt.hidden === true, null);
    ta.value = "Likes blue labels, not red.";
    await save.ls.click();
    const w = log[0] || [];
    ok("note: Save writes a NEW node of the write Type, About this record (link 103)", log.length === 1 && w.length === 2 && w[0].op === "node" && w[0].body.kind === "Note" && w[0].body.text === "Likes blue labels, not red." && typeof w[0].body.at === "string"
      && w[1].op === "link" && w[1].src === "n" && w[1].dst === SUBJ && w[1].kind === 103, w);
    ok("note: never edits or deletes an old one (no fact, no set, no delete op)", w.every((o) => o.op === "node" || o.op === "link"), w.map((o) => o.op));
    cancel.ls.click();
    ok("note: Cancel closes the box", find(no, "shell-note-form").hidden === true && nt.hidden === false, null);
    ok("note: the textarea's name is “Note” (a ShellWords label), not “Only you”", ta.attrs["aria-label"] === "Note" && W.LABELS.note_name === "Note", ta.attrs["aria-label"]);
    ok("note: the note's press says “Edit note” in its tooltip, role button, focusable", /^Edit note \u00b7 .*3 Dec/.test(nt.attrs.title) && nt.attrs.role === "button" && nt.tabIndex === 0 && W.LABELS.note_edit === "Edit note", nt.attrs);
    nt.ls.click(); ta.value = "x".repeat(2001); await save.ls.click();
    ok("note: past 2000 characters Save writes nothing and shows the Shell's refusal", log.length === 1 && !!find(no, "shell-ref-said"), [log.length, !!find(no, "shell-ref-said")]);
    ta.value = "y".repeat(2000); await save.ls.click();
    ok("note: exactly 2000 characters is written", log.length === 2 && log[1][0].body.text.length === 2000, log.length);

    // 5 · empty states
    const log5 = [], d5 = await C.draw(doc, comp([page, main, people([]), links("Linked from", []), note({})]), K, brainOf(log5), SUBJ), f5 = frameOf(d5);
    ok("empty: no people, no links, nothing drawn (hidden, no heading)", !find(f5, "shell-aside-people") && !find(f5, "shell-aside-links") && all(f5, "shell-empty").every((x) => x.hidden), null);
    const n5 = find(f5, "shell-note"), add = find(n5, "shell-note-add");
    ok("empty note: a muted “Add a note…” press, no paragraph", add && add.tagName === "button" && add.textContent === "Add a note…" && !find(n5, "shell-note-text") && !add.disabled, add && add.textContent);
    add.ls.click(); const ta5 = find(n5, "shell-note-input"), sv5 = all(find(n5, "shell-note-form"), "shell-ref-move")[1];
    ok("empty note: the press opens an empty textarea", find(n5, "shell-note-form").hidden === false && ta5.value === "", ta5.value);
    ta5.value = "   "; sv5.ls.click();
    ok("empty note: blank text writes nothing", log5.length === 0, log5);
    const d6 = await C.draw(doc, comp([page, main, note({ write: "note; drop" })]), K, brainOf([]), SUBJ);
    ok("a write that is no Type name: the press is off", find(find(frameOf(d6), "shell-note"), "shell-note-add").disabled === true, null);
    const d7 = await C.draw(doc, comp([page, main, note({})]), K, { ask: async () => ({}) }, SUBJ);
    ok("no brain.write: the press is off", find(find(frameOf(d7), "shell-note"), "shell-note-add").disabled === true, null);

    // 6 · the aside in the page's declared order: people, links, Fields (the Page's place), note, sources
    const dO = await C.draw(doc, comp([people(P), links("Part of", L), page, note({}), main, { c: "section", p: { title: "Sources", side: "on" }, kids: [{ c: "sources", p: { items: [{ name: "x" }] } }] }]), K, brainOf([]), SUBJ);
    const rO = find(frameOf(dO), "shell-rail"), kindOf = (x) => x.cls.has("shell-aside-people") ? "people" : x.cls.has("shell-aside-links") ? "links" : x.cls.has("shell-fields") ? "fields" : x.cls.has("shell-note") ? "note" : x.cls.has("shell-section") ? "sources" : "?";
    const ordN = (x) => Number(([...x.cls].find((c) => /^shell-n\d+$/.test(c)) || "shell-n99").slice(7));
    const seq = rO.children.map(kindOf), byOrder = rO.children.slice().sort((a, b) => ordN(a) - ordN(b)).map(kindOf);
    ok("order: the aside as declared (people, links, Fields, note, sources), in the DOM and by css order", seq.join() === "people,links,fields,note,sources" && byOrder.join() === seq.join(), [seq, byOrder]);
    ok("order: the head still on top", find(frameOf(dO), "shell-record-top") && frameOf(dO).children.indexOf(find(frameOf(dO), "shell-record-top")) < frameOf(dO).children.indexOf(find(frameOf(dO), "shell-main")), null);
  } catch (e) { ok("draw ran", false, String(e && e.stack || e)) }

  // 7 · the look and the code's rules
  const css = require("./source.js").css(/shell-(aside|person-|link-item|link-miss|note)/);
  ok("css: palette tokens only", css.length > 500 && !/#[0-9a-f]{3,8}\b|rgba?\(/i.test(css), null);
  ok("css: person rows 9px 12px, 10 px gap, name 14 px 600, sub 12 px, hover the band", /\.shell-person-row \{[^}]*gap: 10px; padding: 9px 12px/.test(css) && /\.shell-person-name \{[^}]*font-size: 14px; font-weight: 600/.test(css)
    && /\.shell-person-sub \{ font-size: 12px; color: var\(--text-3\)/.test(css) && /a\.shell-person-row:hover \{ background: var\(--band\)/.test(css), null);
  ok("css: links 13 px, line height 1.7, “ · ” between, missing muted", /\.shell-aside-links-row \{[^}]*font-size: 13px; line-height: 1\.7/.test(css) && /\.shell-link-item \+ \.shell-link-item::before \{ content: " \\00b7 "/.test(css) && /\.shell-link-miss \{ color: var\(--text-3\)/.test(css), null);
  ok("css: Note — label 11 px 600 uppercase, note 14 px / 1.55, Add a note… dashed --border underline", /\.shell-note-label \{[^}]*font-size: 11px; font-weight: 600[^}]*uppercase/.test(css) && /\.shell-note-text \{[^}]*font-size: 14px; line-height: 1\.55/.test(css)
    && /\.shell-note-add \{[^}]*padding: 8px 0[^}]*border-bottom: 1px dashed var\(--border\)/.test(css) && !/--line-2|var\(--fill\)/.test(css), null);
  const pkg = require("./source.js").source;
  ok("palette: one border colour, one fill", !/^    line_2 = /m.test(pkg) && (pkg.match(/^    fill = /mg) || []).length === 1, null);
  const js = fs.readFileSync(path.join(__dirname, "../ui/compose.js"), "utf8"), blk = js.split("function asideList(")[1].split("function recordHref(")[0];
  ok("code: no innerHTML, no words of its own, no Type names", !/innerHTML/.test(blk) && !/textContent\s*=\s*["']/.test(blk) && !/"(Only you|Add a note|Save|Cancel|Note|Person|Company)"/.test(blk), null);
  ok("code: writeAbout refuses past NOTE_MAX (2000) in code, not only maxLength", /var NOTE_MAX = 2000;/.test(js) && /function writeAbout\(kind, text\) \{ if \(String\(text\)\.length > NOTE_MAX\) return Promise\.reject/.test(js), null);
  ok("code: Note writes through the shared writeAbout (Addfact's node path too)", /writeAbout\(kind, t\)/.test(blk) && /anode \? writeAbout\(anode, t\)/.test(js), null);
  ok("the Shell names its version", /"Shell", "(1\.99\.\d+|[2-9]\.\d+\.\d+)"/.test(require("./source.js").source), null);
  console.log(fails ? fails + " failed" : "record aside all passed"); process.exit(fails ? 1 : 0);
})();
