// node brain/packages/shell/tests/record_head_mock_test.js · a record's head: one Add to space (the page bar's), the head a column (name, role line, lead, filings), no word broken mid-word, a press
// never shrunk below its label, Peek and a phone stacked. Test data only.
const fs = require("fs"), path = require("path");
const host = require("../ui/host.js");
let fails = 0; const ok = (n, c, why) => { console.log((c ? "ok  " : "FAIL") + " " + n + (c ? "" : " " + JSON.stringify(why))); if (!c) fails++ };

// test data: a Person's composition: a frame with photo, lead, role line and its two filings
const space = { c: "filing", p: { label: "Add to space", kind: "Space", name: "Test Person", new: "New space" } };
const company = { c: "filing", p: { label: "Link company", kind: "Company", link: "102", new: "New company" } };
const panel = { c: "filing", p: { label: "Add to space", kind: "Space", key: "row-1" } };
const job = { c: "job", p: { label: "Research" } };
const comp = { v: "composition.v1", reads: { a: { pick: "x" } }, page: { c: "frame", p: { title: "Test Person", lede: "A lead.", image: "", meta: [{ value: "Role, Co" }] }, kids: [job, space, company, panel] } };

const out = host.noBarTwin(comp);
const kinds = out.page.kids.map((k) => k.p.label + (k.p.link ? "/" + k.p.link : "") + (k.p.key ? "/" + k.p.key : ""));
ok("the page under the bar: the head's own Add to space is left out (the page bar has it)", !out.page.kids.includes(space), kinds);
ok("Link company stays (a link kind, not a filing of the record)", out.page.kids.includes(company), kinds);
ok("a filing of another record (key) stays", out.page.kids.includes(panel), kinds);
ok("the rest of the page is untouched, in order", out.page.kids[0] === job && out.page.p === comp.page.p && out.reads === comp.reads, kinds);
ok("the composition given is not changed", comp.page.kids.length === 4, comp.page.kids.length);
ok("a page with no such filing comes back as it was", host.noBarTwin({ page: { c: "frame", kids: [company] } }).page.kids.length === 1 && host.noBarTwin(null) === null, null);

const H = fs.readFileSync(path.join(__dirname, "../ui/host.js"), "utf8");
ok("a record's full page (under the page bar) draws through noBarTwin, both ways in", (H.match(/frame\.show\(noBarTwin\(z\.page\)/g) || []).length === 2, null);
ok("Peek (no page bar) keeps its Add to space: it draws through noDrawers only", /: z \? noDrawers\(z\.page\) : EMPTY/.test(H), null);
const fn = H.split("function noBarTwin")[1].split("\n  }\n")[0];
ok("noBarTwin writes no words and no markup", !/innerHTML|textContent|"Add to space"/.test(fn), null);
const S = fs.readFileSync(path.join(__dirname, "../ui/sidebar.js"), "utf8");
ok("the page bar holds the space press for every record page", /\(menu \|\| spaceSlot\)\.appendChild\(press\(LABELS\.share_page, subject, "space"/.test(S) && /spaceSlot\.hidden = !subject/.test(S), null);

const css = fs.readFileSync(path.join(__dirname, "../ui/shell.css"), "utf8");
const blk = require("./source.js").css(/shell-frame > header\.shell-head:is|shell-head \.shell-page-title|shell-fileto-(btn|chip)|shell-head-(names|tags?|filings|with-av)|shell-peek \.shell-head/);
const HEAD = "\\.shell-frame > header\\.shell-head:is\\(\\.shell-head-with-av, :has\\(> \\.shell-head-filings\\)\\)";
ok("the record's header is a column, never one squeezed row", new RegExp(HEAD + " \\{[^}]*display: flex; flex-direction: column;[^}]*overflow-wrap: normal; word-break: normal").test(blk), null);
ok("its parts: never shrunk, min-width 0, the page's width at most", new RegExp(HEAD + " > \\* \\{[^}]*flex: none; min-width: 0; max-width: 100%").test(blk), null);
ok("in order: name, then role line, then lead, then filings", [":is\\(\\.shell-title, \\.shell-title-row\\) \\{ order: 1;", "\\.shell-head-meta \\{ order: 2;", "\\.shell-lede \\{ order: 3;", "\\.shell-head-filings \\{ order: 4;"].every((x) => new RegExp(HEAD + " > " + x).test(blk)), null);
ok("the name wraps at spaces only", new RegExp(HEAD + " > :is\\(\\.shell-title, \\.shell-title-row\\) \\{[^}]*overflow-wrap: normal; word-break: normal").test(blk)
  && /\.shell-head \.shell-page-title \{[^}]*overflow-wrap: normal; word-break: normal/.test(css) && !/\.shell-head \.shell-page-title \{[^}]*anywhere/.test(css), null);
ok("presses and chips never shrink below their label", /\.shell-head-filings > \.shell-fileto, \.shell-fileto-btn, \.shell-fileto-chip, \.shell-head-tags > \*, \.shell-head-tag, \.shell-ref-chip \{ flex-shrink: 0; white-space: nowrap; \}/.test(blk)
  && /\.shell-fileto-btn, \.shell-fileto-chip \{ min-width: max-content; \}/.test(blk), null);
ok("the head's row: the name column flexible (min-width 0), the tags not squeezed", /\.shell-head-names \{ flex: 1 1 12em; min-width: 0; \}/.test(blk) && /\.shell-head-tags \{ flex-shrink: 0; \}/.test(blk), null);
ok("Peek stacks: the photo on top, the rest under it", /\.shell-peek \.shell-head-with-av \{ padding-left: 0; padding-top: \d+px; \}/.test(blk) && /\.shell-peek \.shell-head-tags \{ flex-basis: 100%/.test(blk), null);
ok("a phone stacks: the photo on top", /@media \(max-width: 599px\) \{\s*\.shell-head-with-av \{ padding-left: 0; padding-top: 96px; \}/.test(css), null);
ok("no colour of its own in these rules", blk.length > 1000 && !/#[0-9a-f]{3,8}\b|\bred\b|--danger|--warning/i.test(blk), null);
const P = require("./source.js").source;
ok("the Shell's version line reads a version of 1.99 or later", /"Shell", "(1\.99\.\d+|[2-9]\.\d+\.\d+)",/.test(P), null);
console.log(fails ? fails + " failed" : "record head mock all passed"); process.exit(fails ? 1 : 0);
