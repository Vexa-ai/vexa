// Unit tests for merge-card-gate.mjs: the value-fsm verdict + wait logic (issue #655), the
// acceptance row over closing-issue bodies (issue #712), the architecture + security pass rows
// bound to the head sha, and merge-card-pass.yml's choice of which run to re-run.
// Run: node --test scripts/merge-card-gate.test.mjs
//
// #655 regression: a non-terminal value-fsm run (queued|in_progress, conclusion === null) on the
// head sha was collapsed to "failure", red-carding a PR whose value-fsm was on its way to green.
// The fix makes the verdict four-state and WAITS for a terminal read before red-carding.
//
// #712 regression: PR #623's `Closes #622` auto-closed #622 with its live acceptance leg (a plain
// bullet, no ✅) undelivered — the acceptance row must catch both the checkbox and bullet shapes.

import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import * as gate from "./merge-card-gate.mjs";
import {
  verdictFromRuns,
  waitForTerminalValueFsm,
  openAcceptanceLegs,
  acceptanceFromIssues,
  passMarkers,
  passRow,
  cardOk,
  renderCard,
} from "./merge-card-gate.mjs";
import { guardTree } from "./test-tree.mjs";

guardTree();

const run = (o) => ({ name: "value-fsm", started_at: "2026-07-16T20:07:14Z", ...o });

// ── verdictFromRuns — pure, fixture-driven ──────────────────────────────────────────────────────

test("in_progress run (conclusion null) → pending, NOT failure (the #655 bug)", () => {
  assert.equal(verdictFromRuns([run({ status: "in_progress", conclusion: null })]), "pending");
});

test("queued run → pending", () => {
  assert.equal(verdictFromRuns([run({ status: "queued", conclusion: null })]), "pending");
});

test("completed + success → success", () => {
  assert.equal(verdictFromRuns([run({ status: "completed", conclusion: "success" })]), "success");
});

test("completed + failure → failure", () => {
  assert.equal(verdictFromRuns([run({ status: "completed", conclusion: "failure" })]), "failure");
});

test("completed + cancelled → failure (terminal non-success red-cards)", () => {
  assert.equal(verdictFromRuns([run({ status: "completed", conclusion: "cancelled" })]), "failure");
});

test("no value-fsm run → absent", () => {
  assert.equal(verdictFromRuns([{ name: "gates", status: "completed", conclusion: "success" }]), "absent");
});

test("newest run wins: a fresh in_progress re-run supersedes an old success → pending", () => {
  assert.equal(
    verdictFromRuns([
      run({ started_at: "2026-07-16T19:00:00Z", status: "completed", conclusion: "success" }),
      run({ started_at: "2026-07-16T20:07:14Z", status: "in_progress", conclusion: null }),
    ]),
    "pending",
  );
});

// ── waitForTerminalValueFsm — injected read/sleep, no network or real clock ──────────────────────

test("A1: in_progress → wait → success (poll settles to the real verdict)", async () => {
  const seq = [
    [run({ status: "in_progress", conclusion: null })],
    [run({ status: "in_progress", conclusion: null })],
    [run({ status: "completed", conclusion: "success" })],
  ];
  let i = 0, sleeps = 0;
  const verdict = await waitForTerminalValueFsm("sha", {
    read: () => seq[Math.min(i++, seq.length - 1)],
    wait: async () => { sleeps++; },
    attempts: 5, delayMs: 0,
  });
  assert.equal(verdict, "success");
  assert.equal(sleeps, 2, "backed off twice before the terminal read");
});

test("A3: terminal failure fails immediately, no wasted polling", async () => {
  let reads = 0;
  const verdict = await waitForTerminalValueFsm("sha", {
    read: () => { reads++; return [run({ status: "completed", conclusion: "failure" })]; },
    wait: async () => { throw new Error("should not sleep on a terminal read"); },
    attempts: 5, delayMs: 0,
  });
  assert.equal(verdict, "failure");
  assert.equal(reads, 1);
});

test("missing run: never registers → stays pending/absent, fails loudly (not silently green)", async () => {
  const verdict = await waitForTerminalValueFsm("sha", {
    read: () => [], // value-fsm never appears
    wait: async () => {},
    attempts: 3, delayMs: 0,
  });
  assert.notEqual(verdict, "success"); // the invariant: success must be positively observed
  assert.equal(verdict, "absent");
});

test("stuck in_progress → timeout → pending (caller red-cards, not green)", async () => {
  const verdict = await waitForTerminalValueFsm("sha", {
    read: () => [run({ status: "in_progress", conclusion: null })],
    wait: async () => {},
    attempts: 4, delayMs: 0,
  });
  assert.equal(verdict, "pending");
  assert.notEqual(verdict, "success");
});

// ── the ACCEPTANCE row — pure over closing-issue bodies, both house shapes (#712) ───────────────

test("RED, checkbox shape: one ticked + one unchecked leg → not mergeable, row names issue + count", () => {
  const body = [
    "## Value",
    "> the value line",
    "## Acceptance",
    "- [x] offline unit leg — delivered",
    "- [ ] live operator run",
  ].join("\n");
  assert.equal(openAcceptanceLegs(body), 1);
  const row = acceptanceFromIssues([{ number: 900, body }]);
  assert.equal(row.ok, false); // card verdict: not mergeable
  assert.match(row.why, /issue #900 has 1 undelivered acceptance leg\(s\)/);
  assert.match(row.why, /re-link as Part of #900/);
});

// The historical control: #622's ACTUAL acceptance section (fetched 2026-07-17) — bullets, not
// checkboxes. One leg carries a trailing ✅ (delivered), the live-operator leg is a plain bullet.
// A naive `- [ ]` count scores this "0 unchecked" and lets `Closes #622` auto-close it — exactly
// how PR #623 silently dropped the live leg (re-filed as #710). The guard must catch it.
const ISSUE_622_BODY = [
  "## How it runs",
  "Operator-run behind `VEXA_TX_KEY` (hits the paid hosted STT; nondeterministic) — NOT a CI gate. Re-run on STT-model bump; the generated `.txt` output is committed and pinned by `hallucination-filter.test.ts`.",
  "",
  "## Acceptance",
  "- Offline: the pure core (language set, non-speech corpus incl. RMS-0 silence, sweep with dedup + per-language failure isolation, provenance-headed sorted output) is unit-tested with a fake transcribe. ✅",
  "- Live (operator): a real run produces `<lang>.harvested.txt` for the languages that hallucinate; the reporter's #613 ja/tr phrases appear among them.",
  "",
  "Complements #619's near-silent RMS gate (gate stops silence at source; harvested list catches non-silent noise that passes the gate but still hallucinates) and supersedes the hand lists as the phrase SOURCE.",
].join("\n");

test("RED, historical control (#622's real bullet shape): plain bullet without ✅ is an open leg", () => {
  assert.equal(openAcceptanceLegs(ISSUE_622_BODY), 1); // the live-operator leg #623 dropped
  const row = acceptanceFromIssues([{ number: 622, body: ISSUE_622_BODY }]);
  assert.equal(row.ok, false); // the incident that motivated the row is demonstrably caught
  assert.match(row.why, /issue #622 has 1 undelivered acceptance leg\(s\)/);
});

test("GREEN: all legs delivered (ticked boxes / ✅ bullets) → row ✅; no closing ref (Part of) → row absent", () => {
  const boxes = "## Acceptance\n- [x] leg one\n- [x] leg two";
  const bullets = "## Acceptance\n- leg one ✅\n- leg two ✅";
  assert.equal(openAcceptanceLegs(boxes), 0);
  assert.equal(openAcceptanceLegs(bullets), 0);
  const row = acceptanceFromIssues([{ number: 901, body: boxes }, { number: 902, body: bullets }]);
  assert.equal(row.ok, true); // mergeable
  assert.match(row.why, /#901, #902/);
  // `Part of #N` is a plain reference — closingIssuesReferences is empty, the row does not exist.
  assert.equal(acceptanceFromIssues([]), null);
});

test("precision control: an unchecked box OUTSIDE the Acceptance section does not trip the row", () => {
  const body = [
    "## Plan",
    "- [ ] refactor the parser", // a plan checklist, not an acceptance leg
    "## Acceptance",
    "- [x] the one real leg",
    "## Refs",
    "- [ ] not acceptance either (section ended at the same-level heading)",
  ].join("\n");
  assert.equal(openAcceptanceLegs(body), 0);
  assert.equal(acceptanceFromIssues([{ number: 903, body }]).ok, true);
});

// ── the ARCHITECTURE and SECURITY pass rows — pure over PR comments, bound to the head sha ──────

const HEAD = "1111111111111111111111111111111111111111";
const OLD = "2222222222222222222222222222222222222222";
const MAINTAINERS = new Set(["maint", "admin-person"]);
const isMaintainer = (login) => MAINTAINERS.has(login);
const comment = (login, body, extra = {}) => ({ user: { login, type: "User" }, body, html_url: `https://example.test/c/${login}`, ...extra });
// A pass or waiver marker names the receipt `ok` unless the test names another (RECEIPTS ARE THE GATE).
const withReceipt = (verdict, extra) => (/^(pass|waived)$/.test(verdict) && !/receipt=/.test(extra) ? (extra ? extra + " " : "") + "receipt=ok" : extra);
const marker = (kind, sha, verdict, extra = "") => {
  const e = withReceipt(verdict, extra);
  return `<!-- vexa-pass:${kind} sha=${sha} verdict=${verdict}${e ? " " + e : ""} -->`;
};
const PR = "o/r#4242";
const receiptFor = (extra = {}) => ({ schema: "vexa-merge/review.v1", pr: PR, head_sha: HEAD, verdict: "GO", reviewer: "Core seat (non-author)", author: "UI", checked: "x", ...extra });
const RECEIPTS = { ok: receiptFor() };
const loadReceipt = (id) => { if (!Object.hasOwn(RECEIPTS, id)) throw new Error("is missing from the receipt store"); return RECEIPTS[id]; };
const opts = { head: HEAD, isMaintainer, pr: PR, loadReceipt };

test("pass markers: parses kind, full sha, verdict and extra fields; ignores prose that names no marker", () => {
  const body = [
    marker("architecture", HEAD, "pass"),
    marker("security", HEAD, "pass", "findings=0"),
    "Architecture pass done.",
    "no marker here: vexa-pass:architecture sha=deadbeef",
  ].join("\n");
  assert.deepEqual(passMarkers(body), [
    { kind: "architecture", sha: HEAD, verdict: "pass", fields: { sha: HEAD, verdict: "pass", receipt: "ok" } },
    { kind: "security", sha: HEAD, verdict: "pass", fields: { sha: HEAD, verdict: "pass", findings: "0", receipt: "ok" } },
  ]);
  assert.deepEqual(passMarkers(""), []);
  assert.deepEqual(passMarkers(undefined), []);
});

test("RED, no marker: the row fails and names exactly what is missing", () => {
  for (const kind of ["architecture", "security"]) {
    const row = passRow(kind, [comment("maint", "LGTM")], opts);
    assert.equal(row.ok, false);
    assert.equal(row.state, "missing");
    assert.match(row.why, new RegExp(`^no ${kind} pass on head 1111111`));
    assert.match(row.why, new RegExp(`<!-- vexa-pass:${kind} sha=<full head sha> verdict=pass receipt=<receipt id> -->`));
    assert.match(row.why, /write or admin/);
  }
  assert.equal(passRow("architecture", [], opts).ok, false);
  assert.equal(passRow("architecture", null, opts).ok, false);
});

test("RED, stale sha: a pass for an older head does not count, and the row says re-run", () => {
  const row = passRow("architecture", [comment("maint", marker("architecture", OLD, "pass"))], opts);
  assert.equal(row.ok, false);
  assert.equal(row.state, "stale");
  assert.match(row.why, /^architecture pass on record is for 2222222, head is 1111111 — re-run/);
});

test("RED, non-maintainer: a marker from an account without write or admin does not count", () => {
  const row = passRow("security", [comment("drive-by", marker("security", HEAD, "pass"))], opts);
  assert.equal(row.ok, false);
  assert.equal(row.state, "missing");
  assert.match(row.why, /@drive-by/);
  assert.match(row.why, /does not count/);
});

test("GREEN, pass: a maintainer's marker for the current head passes the row", () => {
  const row = passRow("architecture", [comment("maint", marker("architecture", HEAD, "pass"))], opts);
  assert.equal(row.ok, true);
  assert.equal(row.state, "pass");
  assert.match(row.why, /^pass on head 1111111, receipt ok \(posted by @maint\)/);
  // the head match is case-insensitive (a sha pasted in upper case is the same sha)
  assert.equal(passRow("architecture", [comment("maint", marker("architecture", HEAD.toUpperCase(), "pass"))], opts).ok, true);
});

test("GREEN, waived with waived-by: passes, and the row names who recorded it and whom it names", () => {
  const row = passRow("security", [comment("maint", marker("security", HEAD, "waived", "waived-by=@admin-person"))], opts);
  assert.equal(row.ok, true);
  assert.equal(row.state, "waived");
  assert.match(row.why, /^waived on head 1111111: waiver recorded by @maint, names @admin-person, receipt ok/);
  // the leading @ is optional
  assert.equal(passRow("security", [comment("maint", marker("security", HEAD, "waived", "waived-by=admin-person"))], opts).ok, true);
});

test("S5: waived-by counts only inside its own marker — not elsewhere in the comment, not from a sibling marker", () => {
  const elsewhere = passRow("security", [comment("maint", `${marker("security", HEAD, "waived")}\nwaived-by=@admin-person`)], opts);
  assert.equal(elsewhere.ok, false);
  assert.equal(elsewhere.state, "invalid");
  const both = [marker("architecture", HEAD, "waived", "waived-by=@admin-person"), marker("security", HEAD, "waived")].join("\n");
  assert.equal(passRow("architecture", [comment("maint", both)], opts).ok, true);
  assert.equal(passRow("security", [comment("maint", both)], opts).ok, false);
});

test("S5: waived-by must name an account with write or admin; a value that is not a login is never looked up", () => {
  const asked = [];
  const spy = (login) => { asked.push(login); return MAINTAINERS.has(login); };
  const named = passRow("security", [comment("maint", marker("security", HEAD, "waived", "waived-by=@founder"))], { head: HEAD, isMaintainer: spy });
  assert.equal(named.ok, false);
  assert.equal(named.state, "invalid");
  assert.match(named.why, /@founder/);
  assert.match(named.why, /write or admin/);
  for (const who of ["$(id)", "a;b", "-lead", "trail-", "x".repeat(40), "@"]) {
    const row = passRow("security", [comment("maint", marker("security", HEAD, "waived", `waived-by=${who}`))], { head: HEAD, isMaintainer: spy });
    assert.equal(row.ok, false, who);
    assert.equal(row.state, "invalid", who);
  }
  assert.deepEqual([...new Set(asked)].sort(), ["founder", "maint"], "only the commenter and a well-formed waived-by login reach the permission check");
});

test("RED, waived without waived-by: the waiver does not pass the row", () => {
  for (const body of [marker("security", HEAD, "waived"), marker("security", HEAD, "waived", "waived-by=")]) {
    const row = passRow("security", [comment("maint", body)], opts);
    assert.equal(row.ok, false, body);
    assert.equal(row.state, "invalid");
    assert.match(row.why, /waived-by=/);
  }
});

test("the kinds do not substitute: a security pass never clears the architecture row", () => {
  const comments = [comment("maint", marker("security", HEAD, "pass"))];
  assert.equal(passRow("security", comments, opts).ok, true);
  assert.equal(passRow("architecture", comments, opts).ok, false);
});

test("the newest maintainer verdict on head wins: a later fail supersedes an earlier pass", () => {
  const row = passRow("security", [
    comment("maint", marker("security", HEAD, "pass")),
    comment("admin-person", marker("security", HEAD, "fail", "findings=2")),
  ], opts);
  assert.equal(row.ok, false);
  assert.equal(row.state, "invalid");
  assert.match(row.why, /verdict=fail/);
  assert.match(row.why, /2 finding/);
});

test("the merge card's own comment never counts: it is skipped by its bot author, even when it quotes a marker for the head", () => {
  const everyone = () => true; // even if the bot's login passed the permission check
  const card = comment("github-actions[bot]", `<!-- merge-card -->\n${marker("architecture", HEAD, "pass")}`, { user: { login: "github-actions[bot]", type: "Bot" } });
  assert.equal(passRow("architecture", [card], { head: HEAD, isMaintainer: everyone }).ok, false);
});

test("R2-S2: a maintainer's revocation that quotes the card marker is not ignored", () => {
  const thread = [
    comment("maint", marker("security", HEAD, "pass")),
    comment("maint", `${marker("security", HEAD, "fail")}\nRevoking: the \`${gate.CARD_MARKER}\` comment read a stale run.`),
  ];
  const row = passRow("security", thread, opts);
  assert.equal(row.ok, false);
  assert.match(row.why, /verdict=fail/);
  // a revocation written below prose does not count as a verdict, but as the newest marker for the
  // head it still blocks the earlier pass, and the row says where it has to stand
  const below = passRow("security", [thread[0], comment("maint", `Revoking.\n${marker("security", HEAD, "fail")}`)], opts);
  assert.equal(below.ok, false);
  assert.match(below.why, /first line of the comment/);
  // nor is a maintainer's pass lost for mentioning the card marker
  assert.equal(passRow("architecture", [comment("maint", `${gate.CARD_MARKER}\n${marker("architecture", HEAD, "pass")}`)], opts).ok, true);
});

test("a short sha is named as the defect, not reported as a stale pass", () => {
  const row = passRow("architecture", [comment("maint", marker("architecture", HEAD.slice(0, 7), "pass"))], opts);
  assert.equal(row.ok, false);
  assert.match(row.why, /full 40-character head sha/);
});

test("the card: both rows render, and the verdict fails without both passes", () => {
  const base = { num: 4242, valueOk: true, valueWhy: "fixture", diffOk: true, diffWhy: "fixture", acceptance: null };
  const architecture = passRow("architecture", [comment("maint", marker("architecture", HEAD, "pass"))], opts);
  const securityMissing = passRow("security", [], opts);
  const securityWaived = passRow("security", [comment("maint", marker("security", HEAD, "waived", "waived-by=@admin-person"))], opts);

  assert.equal(cardOk({ ...base, architecture, security: securityMissing }), false);
  assert.equal(cardOk({ ...base, architecture: securityMissing, security: securityWaived }), false);
  assert.equal(cardOk({ ...base, architecture, security: securityWaived }), true);
  // the passes never buy the other rows
  assert.equal(cardOk({ ...base, valueOk: false, architecture, security: securityWaived }), false);

  const red = renderCard({ ...base, architecture, security: securityMissing, ok: false });
  assert.match(red, /^<!-- merge-card -->\n/);
  assert.match(red, /\| \*\*Architecture\*\* \| ✅ \| pass on head 1111111, receipt ok \(posted by @maint\)/);
  assert.match(red, /\| \*\*Security\*\* \| ❌ \| no security pass on head 1111111/);
  assert.match(red, /\*\*Not mergeable yet\*\*/);

  const green = renderCard({ ...base, architecture, security: securityWaived, ok: true });
  assert.match(green, /\| \*\*Security\*\* \| ✅ waived \| waived on head 1111111: waiver recorded by @maint, names @admin-person, receipt ok/);
  assert.match(green, /\*\*Ready to merge\*\*/);
  // the rows sit after the existing ones, Architecture before Security
  const lines = green.split("\n");
  const at = (label) => lines.findIndex((l) => l.startsWith(`| **${label}**`));
  assert.ok(at("Diff") < at("Architecture") && at("Architecture") < at("Security"));
});

test("the rendered card never carries a marker that a pass row would accept", () => {
  const rendered = renderCard({
    num: 4242, ok: false, valueOk: true, valueWhy: "x", diffOk: true, diffWhy: "x", acceptance: null,
    architecture: passRow("architecture", [], opts), security: passRow("security", [], opts),
  });
  assert.deepEqual(passMarkers(rendered).filter((m) => m.sha.toLowerCase() === HEAD), []);
});

// ── S1: only a marker in the comment's normal text counts ───────────────────────────────────────

test("S1: a marker in inline code, a fenced or indented block, a quote or mid-sentence does not count", () => {
  const m = marker("architecture", HEAD, "pass");
  const quoted = [
    "Post this when done: `" + m + "`",
    "``" + m + "``",
    "```\n" + m + "\n```",
    "~~~md\n" + m + "\n~~~",
    "````\n```\n" + m + "\n```\n````", // a longer fence holds a shorter one
    "```\n" + m, //                       an unclosed fence runs to the end
    "1. ```\n   " + m + "\n   ```", //    a fence opened on a list item
    "Example:\n\n    " + m, //            indented code
    "> " + m, //                          someone else's quoted words
    "LGTM " + m, //                       mid-sentence
    // R2-S1: shapes GitHub renders as code that a narrower fence rule would miss
    "- item\n\n    ```\n  " + m + "\n    ```", // a fence opened four spaces in, on a list item's continuation
    "- item\n\n\t```\n  " + m + "\n\t```", //      the same, indented with a tab
    "  ```\n" + m + "\n  ```", //                   a fence opened two spaces in: its content may start at the margin
    "- ```\n  x\n```\n" + m + "\n```", //         the list item ends, and a new fence opens at the margin
    "```\n    ```\n" + m + "\n```", //              a closing fence indented four spaces is content, not a close
    // the round-2 shapes: a marker after code, a quote or a list, which GitHub may hide, still does not count
    "> ```\n> code\n> ```\n" + m,
    "> ```\n> code\n" + m,
    "> ```\n> code\n\n" + m,
    "1. Do this:\n   ```\n   code\n   ```\n" + m,
    "```\ncode\n  ```\n" + m,
    "```\ncode\n```\n" + m,
    "- item\n  " + m,
    "intro\r\n" + m,
    "   " + m, //                          not at column 0
    // the round-3 probe shapes (R3-S1), each a fail-open under fence pairing
    "```x `y`\n```\n" + m + "\n```", //                  P1 a backtick in the info string
    "```npm test``` passes.\n```\n" + m + "\n```", //    P2 a one-line triple-backtick code span
    "<div>\n```\n</div>\n\n```\n" + m + "\n```", //     P3 an odd fence inside an HTML block
    "- item\n  <!--\n```\n" + m + "\n```", //             P4 an unclosed HTML comment in a list item
    "Steps:\n2. ```\n```\n" + m + "\n```", //             P5 `2.` cannot interrupt a paragraph
    "Steps:\n2. ```\n   ```\n" + m + "\n```", //          P7 the same, closer at column 3
    "<!--\n" + m + "\n-->", //                            a comment that does not close on its own line
  ];
  for (const body of quoted) {
    assert.deepEqual(passMarkers(body), [], body);
    assert.equal(passRow("architecture", [comment("maint", body)], opts).ok, false, body);
  }
});

test("R3-S1: markers count in the comment's leading lines — column 0, one comment per line — and nowhere after", () => {
  // a normal pass comment: the markers first, then anything at all
  const body = [
    marker("architecture", HEAD, "pass"),
    "",
    marker("security", HEAD, "pass", "findings=0"),
    "<!-- vexa-agent -->",
    "Architecture pass. The marker format is `" + marker("architecture", OLD, "pass") + "`.",
    "```",
    marker("architecture", HEAD, "fail"),
    "```",
    marker("security", HEAD, "fail"),
  ].join("\n");
  assert.deepEqual(passMarkers(body).map((x) => [x.kind, x.verdict]), [["architecture", "pass"], ["security", "pass"]]);
  assert.equal(passRow("architecture", [comment("maint", body)], opts).ok, true);
  // CRLF line endings, leading blank lines, and trailing space after the comment are still the leading run
  assert.equal(passMarkers(`\r\n  \r\n${marker("security", HEAD, "pass")}  \r\nrest`).length, 1);
  // the round-3 review's suggested comment counts as written
  const r3 = [marker("architecture", HEAD, "pass"), marker("security", HEAD, "pass", "findings=1"), "<!-- vexa-agent -->"].join("\n");
  assert.equal(passMarkers(r3).length, 2);
});

test("R3-S1: a leading line is one comment closed on its own line, checked without an HTML-matching regex", () => {
  const m = marker("security", HEAD, "pass");
  assert.equal(passMarkers(`${m}\t`).length, 1); //               trailing whitespace after the comment
  assert.equal(passMarkers(`<!---->\n${m}`).length, 1); //        an empty comment leads too
  assert.equal(passMarkers(`<!--->\n${m}`).length, 0); //         not closed on its own line: the run ends
  assert.equal(passMarkers(`<!-- a -->x\n${m}`).length, 0); //    text after the comment: the run ends
  // CodeQL's bad-tag-filter flags a regex that matches an HTML comment; the check is string-based
  const src = readFileSync(new URL("./merge-card-gate.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(src, /=\s*\/\^<!--/);
});

test("R3-S1: a maintainer's marker for the head anywhere else says it must be the first line of the comment", () => {
  const row = passRow("security", [comment("maint", "LGTM `" + marker("security", HEAD, "pass") + "`")], opts);
  assert.equal(row.ok, false);
  assert.equal(row.state, "invalid");
  assert.match(row.why, /must be the first line of the comment/);
  // a misplaced marker newer than a counted pass blocks it: placement never grants, it can only take away
  const thread = [comment("maint", marker("security", HEAD, "pass")), comment("maint", "Done.\n" + marker("security", HEAD, "pass"))];
  assert.equal(passRow("security", thread, opts).ok, false);
  // an older misplaced marker is superseded by a newer one that leads its comment
  assert.equal(passRow("security", [thread[1], thread[0]], opts).ok, true);
  // a stranger's misplaced marker changes nothing
  assert.equal(passRow("security", [thread[0], comment("drive-by", "x\n" + marker("security", HEAD, "fail"))], opts).ok, true);
});

// ── S2: a long thread is read newest first, and a cut history fails closed ──────────────────────

const filler = (n, at = {}) => Array.from({ length: n }, (_, i) => at[i] || comment("drive-by", `comment ${i}`));
const pager = (all) => {
  const pages = [];
  return { pages, fetchPage: (p) => { pages.push(p); return all.slice((p - 1) * 100, p * 100); } };
};

test("S2: every page of a thread under the cap is read, oldest first", () => {
  const all = filler(250);
  const { fetchPage, pages } = pager(all);
  const r = gate.readComments(1, all.length, { fetchPage, maxPages: 10 });
  assert.equal(r.truncated, false);
  assert.deepEqual(r.comments, all);
  assert.deepEqual([...pages].sort(), [1, 2, 3]);
});

test("S2: past the cap the NEWEST pages are kept, and the result says the history was cut", () => {
  const all = filler(550);
  const r = gate.readComments(1, all.length, { fetchPage: pager(all).fetchPage, maxPages: 3 });
  assert.equal(r.truncated, true);
  assert.deepEqual(r.comments, all.slice(300));
});

test("S2: comments posted after the PR's comment count was read are still read", () => {
  const all = filler(230);
  const r = gate.readComments(1, 180, { fetchPage: pager(all).fetchPage, maxPages: 10 });
  assert.equal(r.truncated, false);
  assert.deepEqual(r.comments, all);
});

test("S2: a revocation past the first 1,000 comments is read, and a pass cut off by the cap does not count", () => {
  const revoked = filler(1100, {
    0: comment("maint", marker("security", HEAD, "pass")),
    1050: comment("maint", marker("security", HEAD, "fail")),
  });
  const r = gate.readComments(1, revoked.length, { fetchPage: pager(revoked).fetchPage });
  assert.equal(passRow("security", r.comments, { ...opts, truncated: r.truncated }).ok, false);

  const cut = filler(1100, { 0: comment("maint", marker("architecture", HEAD, "pass")) });
  const r2 = gate.readComments(1, cut.length, { fetchPage: pager(cut).fetchPage });
  assert.equal(r2.truncated, true);
  const row = passRow("architecture", r2.comments, { ...opts, truncated: r2.truncated });
  assert.equal(row.ok, false);
  assert.match(row.why, /comment history too long to verify — re-post the pass/);
  // a pass inside the window still counts on a long thread
  const recent = filler(1100, { 1099: comment("maint", marker("architecture", HEAD, "pass")) });
  const r3 = gate.readComments(1, recent.length, { fetchPage: pager(recent).fetchPage });
  assert.equal(passRow("architecture", r3.comments, { ...opts, truncated: r3.truncated }).ok, true);
});

// ── S6: the verdict is bound to the head its check is posted for ────────────────────────────────

// A stand-in for the GitHub API: one PR, its comments, reviews and the maintainer set.
function fakeApi({ head, author = "maint", comments = [], reviews = [], labels = [], files = ["docs/x.md"], checkRuns = [] }) {
  const api = (path) => {
    api.calls.push(path);
    let m;
    if (/\/pulls\/\d+$/.test(path))
      return { number: 4242, draft: false, user: { login: author }, head: { sha: head }, labels: labels.map((name) => ({ name })), comments: comments.length };
    if ((m = path.match(/\/pulls\/\d+\/files\?per_page=100&page=(\d+)$/))) return m[1] === "1" ? files.map((filename) => ({ filename })) : [];
    if (/\/commits\/[0-9a-f]+\/check-runs\?per_page=100$/.test(path)) return { check_runs: checkRuns };
    if ((m = path.match(/\/collaborators\/([^/]+)\/permission$/))) return { permission: MAINTAINERS.has(m[1]) ? "write" : "read" };
    if (/\/pulls\/\d+\/reviews/.test(path)) return reviews;
    if ((m = path.match(/\/issues\/\d+\/comments\?per_page=100&page=(\d+)$/))) return comments.slice((m[1] - 1) * 100, m[1] * 100);
    throw new Error(`unexpected API path ${path}`);
  };
  api.calls = [];
  return api;
}
const cardLoad = (id) => { if (id !== "ok") throw new Error("is missing from the receipt store"); return receiptFor({ pr: gate.prRef(4242) }); };
const passes = (sha) => comment("maint", [marker("architecture", sha, "pass"), marker("security", sha, "pass")].join("\n"));

// ── #1935: the Value row is value-fsm alone; no label is read ─────────────────────────────

const valueFsm = (conclusion) => [{ name: "value-fsm", status: "completed", conclusion, started_at: "2026-10-30T00:00:00Z" }];
const runtimeCard = (opts) =>
  gate.card(4242, { api: fakeApi({ head: HEAD, comments: [passes(HEAD)], files: ["core/x.py"], ...opts }), expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });

test("value row passes on value-fsm green with no label", async () => {
  const c = await runtimeCard({ checkRuns: valueFsm("success") });
  assert.equal(c.valueOk, true);
  assert.equal(c.valueWhy, "value-fsm green on head");
  assert.equal(c.ok, true);
  assert.match(renderCard(c), /\| \*\*Value\*\* \| ✅ \| value-fsm green on head \|/);
});

test("fails when value-fsm is red", async () => {
  // with and without the retired label: the label is never read, so it changes nothing
  for (const labels of [[], ["state: value-signed"]]) {
    const c = await runtimeCard({ labels, checkRuns: valueFsm("failure") });
    assert.equal(c.valueOk, false, `labels=${JSON.stringify(labels)}`);
    assert.equal(c.valueWhy, "value-fsm is failure on head — value-fsm must be green");
    assert.equal(c.diffOk, true);
    assert.equal(c.ok, false);
    assert.match(renderCard(c), /\| \*\*Value\*\* \| ❌ \| value-fsm is failure on head — value-fsm must be green \|/);
  }
});

test("non-runtime passes with no label", async () => {
  const api = fakeApi({ head: HEAD, comments: [passes(HEAD)] });
  const c = await gate.card(4242, { api, expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(c.valueOk, true);
  assert.equal(c.valueWhy, "non-runtime — no value-fsm leg");
  assert.equal(c.ok, true);
  assert.equal(api.calls.some((p) => /check-runs/.test(p)), false, "a non-runtime PR has no value-fsm leg to read");
});

test("S6: a run judges the head its check is posted for; if the PR moved on, it fails and leaves the sticky card alone", async () => {
  const same = await gate.card(4242, { api: fakeApi({ head: HEAD, comments: [passes(HEAD)] }), expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(same.ok, true);

  // the run was triggered for HEAD; by the time it reads the PR, the head is OLD (with passes of its own)
  const api = fakeApi({ head: OLD, comments: [passes(OLD)] });
  const moved = await gate.card(4242, { api, expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(moved.ok, false);
  assert.deepEqual(moved.moved, { from: HEAD, to: OLD });
  assert.equal(api.calls.some((p) => /comments|reviews/.test(p)), false, "nothing is judged against the live head");
  const text = renderCard(moved);
  assert.ok(!text.includes(gate.CARD_MARKER), "a moved run never overwrites the sticky card");
  assert.match(text, /1111111/);
  assert.match(text, /2222222/);
});

test("S6: the Diff row reads approvals against the bound head; a merge_group run binds to the PR's head as queued", async () => {
  const approvedOn = (sha) => [{ state: "APPROVED", user: { login: "maint" }, commit_id: sha }];
  const ok = await gate.card(4242, { api: fakeApi({ head: HEAD, author: "drive-by", reviews: approvedOn(HEAD), comments: [passes(HEAD)] }), expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(ok.diffOk, true);
  const stale = await gate.card(4242, { api: fakeApi({ head: HEAD, author: "drive-by", reviews: approvedOn(OLD), comments: [passes(HEAD)] }), expectedHead: HEAD, readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(stale.diffOk, false);
  // merge_group: no event head (the group commit is not a PR head); a push dequeues the PR
  const queued = await gate.card(4242, { api: fakeApi({ head: HEAD, comments: [passes(HEAD)] }), readClosing: () => [], loadReceipt: cardLoad });
  assert.equal(queued.ok, true);
});

test("S6: both card workflows hand the script the head their check is posted for", () => {
  for (const f of ["merge-card.yml", "merge-card-comment.yml"]) {
    const wf = readFileSync(new URL(`../.github/workflows/${f}`, import.meta.url), "utf8");
    assert.match(wf, /HEAD_SHA: \$\{\{ github\.event\.pull_request\.head\.sha \}\}/, f);
  }
  assert.match(readFileSync(new URL("./merge-card-gate.mjs", import.meta.url), "utf8"), /process\.env\.HEAD_SHA/);
});

// ── A5 and defence in depth ─────────────────────────────────────────────────────────────────────

test("A5: the card marker is one constant, and the comment workflow looks for exactly it", () => {
  assert.equal(gate.CARD_MARKER, "<!-- merge-card -->");
  const wf = readFileSync(new URL("../.github/workflows/merge-card-comment.yml", import.meta.url), "utf8");
  const literals = [...wf.matchAll(/'(<!--[^']*-->)'/g)].map((x) => x[1]);
  assert.ok(literals.length >= 2);
  assert.deepEqual([...new Set(literals)], [gate.CARD_MARKER]);
});

test("no API call goes through a shell: logins from comments never reach a command string", () => {
  const src = readFileSync(new URL("./merge-card-gate.mjs", import.meta.url), "utf8");
  assert.doesNotMatch(src, /\bexecSync\b/);
});

// ── S3 + S4: merge-card-pass re-runs the right run, and never one awaiting approval ─────────────

const PASS_WF = readFileSync(new URL("../.github/workflows/merge-card-pass.yml", import.meta.url), "utf8");
const HAVE_JQ = (() => { try { execFileSync("jq", ["--version"], { stdio: "ignore" }); return true; } catch { return false; } })();
const NO_JQ = !HAVE_JQ && "jq is not installed";
const wfRun = (o) => ({
  id: 1, event: "pull_request", status: "completed", conclusion: "failure", display_title: "a PR title",
  pull_requests: [], head_repository: { full_name: "Vexa-ai/vexa" }, head_branch: "feature", ...o,
});

// The jq filter the workflow uses to pick a run, run against fixture run lists (API order: newest first).
function pickRun(runs, { pr = 7, prefix = "merge-card", repo = "Vexa-ai/vexa", ref = "feature", event = "" } = {}) {
  const prog = PASS_WF.match(/pick='([^']+)'/)?.[1];
  assert.ok(prog, "merge-card-pass.yml defines its run filter as pick='…'");
  return execFileSync("jq", ["-r", "--arg", "title", `${prefix}: PR #${pr}`, "--argjson", "pr", String(pr), "--arg", "repo", repo, "--arg", "ref", ref, "--arg", "event", event, prog], {
    input: JSON.stringify({ workflow_runs: runs }), encoding: "utf8",
  }).trim();
}

test("S3: the run picked is the one that judged THIS PR, not another PR sharing the head", { skip: NO_JQ }, () => {
  // both runs list both PRs: GitHub's pull_requests names every open PR matching the head, not the trigger
  const both = [{ number: 7 }, { number: 8 }];
  assert.equal(pickRun([wfRun({ id: 30, display_title: "merge-card: PR #8", pull_requests: both }), wfRun({ id: 20, display_title: "merge-card: PR #7", pull_requests: both })]), "20 rerun");
  // a run from before run-name existed: matched by its pull_requests list
  assert.equal(pickRun([wfRun({ id: 40, pull_requests: [{ number: 8 }] }), wfRun({ id: 41, pull_requests: [{ number: 7 }] })]), "41 rerun");
  // a fork run carries no pull_requests: matched by head repository and branch
  assert.equal(pickRun([wfRun({ id: 50, head_repository: { full_name: "someone/vexa" } })], { repo: "someone/vexa" }), "50 rerun");
  assert.equal(pickRun([wfRun({ id: 51, head_repository: { full_name: "other/vexa" } })], { repo: "someone/vexa" }), "");
  assert.equal(pickRun([wfRun({ id: 52, head_branch: "other" })]), "");
  // a merge-queue run is never re-run from here, and nothing to pick picks nothing
  assert.equal(pickRun([wfRun({ id: 60, event: "merge_group", display_title: "merge-card", pull_requests: [{ number: 7 }] })]), "");
  assert.equal(pickRun([]), "");
  // the comment workflow's runs carry their own name
  const sticky = { prefix: "merge-card-comment", event: "pull_request_target" };
  assert.equal(pickRun([wfRun({ id: 70, event: "pull_request_target", display_title: "merge-card-comment: PR #7" })], sticky), "70 rerun");
});

test("R2-A1: for the sticky card the pick takes the newest pull_request_target run, never a review run", { skip: NO_JQ }, () => {
  // a fork PR's review-triggered run holds a read-only token and cannot update the card
  const sticky = { prefix: "merge-card-comment", event: "pull_request_target" };
  const runs = [
    wfRun({ id: 91, event: "pull_request_review", display_title: "merge-card-comment: PR #7" }),
    wfRun({ id: 90, event: "pull_request_target", display_title: "merge-card-comment: PR #7" }),
  ];
  assert.equal(pickRun(runs, sticky), "90 rerun");
  assert.equal(pickRun([runs[0]], sticky), "");
  // the check's own workflow takes either event
  assert.equal(pickRun([wfRun({ id: 92, event: "pull_request_review", display_title: "merge-card: PR #7" })]), "92 rerun");
});

test("S4: a run awaiting approval is reported, never re-run; a run in flight is waited for", { skip: NO_JQ }, () => {
  assert.equal(pickRun([wfRun({ id: 80, display_title: "merge-card: PR #7", conclusion: "action_required" })]), "80 approval");
  assert.equal(pickRun([wfRun({ id: 81, display_title: "merge-card: PR #7", status: "in_progress", conclusion: null })]), "81 wait");
});

test("S3: the card workflows name each run after its PR, which is what the pick matches", () => {
  const card = readFileSync(new URL("../.github/workflows/merge-card.yml", import.meta.url), "utf8");
  const sticky = readFileSync(new URL("../.github/workflows/merge-card-comment.yml", import.meta.url), "utf8");
  assert.match(card, /^run-name: .*format\('merge-card: PR #\{0\}', github\.event\.pull_request\.number\)/m);
  assert.match(sticky, /^run-name: "merge-card-comment: PR #\$\{\{ github\.event\.pull_request\.number \}\}"$/m);
  assert.match(PASS_WF, /^\s+rerun merge-card\.yml merge-card ""\s/m);
  assert.match(PASS_WF, /^\s+rerun merge-card-comment\.yml merge-card-comment pull_request_target\s/m);
});

// The workflow's own shell, run with a stand-in `gh` (and `sleep`) on PATH.
function runPassJob({ pr, runs = {} }) {
  const lines = PASS_WF.split("\n");
  const at = lines.findIndex((l) => /^\s+run: \|\s*$/.test(l));
  const indent = lines[at + 1].match(/^ */)[0].length;
  const body = [];
  for (const l of lines.slice(at + 1)) { if (l.trim() && l.match(/^ */)[0].length < indent) break; body.push(l.slice(indent)); }
  const dir = mkdtempSync(join(tmpdir(), "merge-card-pass-"));
  try {
    writeFileSync(join(dir, "job.sh"), body.join("\n"));
    writeFileSync(join(dir, "fixtures.json"), JSON.stringify({ pr, runs }));
    writeFileSync(join(dir, "gh"), [
      "#!/usr/bin/env node",
      'const fs = require("fs"), path = require("path"), a = process.argv.slice(2);',
      'fs.appendFileSync(path.join(__dirname, "calls.log"), a.join(" ") + "\\n");',
      'const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures.json"), "utf8"));',
      'if (a.includes("-X")) process.exit(0);',
      "const url = a[1]; let m;",
      // an array of PRs answers successive reads in turn: the head can move while the job waits
      'if (/\\/pulls\\/\\d+$/.test(url)) {',
      '  let pr = fx.pr;',
      '  if (Array.isArray(pr)) { const f = path.join(__dirname, "pr.n"); const n = fs.existsSync(f) ? +fs.readFileSync(f, "utf8") : 0; fs.writeFileSync(f, String(n + 1)); pr = pr[Math.min(n, pr.length - 1)]; }',
      '  if (!pr) process.exit(1); process.stdout.write(JSON.stringify(pr));',
      '}',
      'else if ((m = url.match(/workflows\\/([^/]+)\\/runs/))) process.stdout.write(JSON.stringify({ workflow_runs: fx.runs[m[1]] || [] }));',
      "else process.exit(1);",
    ].join("\n"));
    writeFileSync(join(dir, "sleep"), "#!/bin/sh\nexit 0\n");
    chmodSync(join(dir, "gh"), 0o755);
    chmodSync(join(dir, "sleep"), 0o755);
    const out = execFileSync("bash", ["-e", join(dir, "job.sh")], {
      env: { ...process.env, PATH: `${dir}:${process.env.PATH}`, REPO: "Vexa-ai/vexa", PR: "7", GH_TOKEN: "x" }, encoding: "utf8",
    });
    let calls = [];
    try { calls = readFileSync(join(dir, "calls.log"), "utf8").trim().split("\n"); } catch {}
    return { out, calls, reruns: calls.filter((c) => c.includes("-X POST")).map((c) => c.match(/runs\/(\d+)\/rerun/)[1]) };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}
const prJson = (sha) => ({ number: 7, head: { sha, ref: "feature", repo: { full_name: "Vexa-ai/vexa" } } });

test("S3: an empty or unreadable head stops the job before it lists any run", { skip: NO_JQ }, () => {
  for (const pr of [prJson(""), prJson(null), prJson("not-a-sha"), null]) {
    const r = runPassJob({ pr, runs: { "merge-card.yml": [wfRun({ id: 9, display_title: "merge-card: PR #7" })] } });
    assert.deepEqual(r.reruns, [], JSON.stringify(pr));
    assert.equal(r.calls.some((c) => c.includes("/runs")), false, JSON.stringify(pr));
    assert.match(r.out, /::warning ::merge-card-pass/);
  }
});

test("S3 + S4: the job re-runs this PR's runs on the head, and skips one awaiting approval", { skip: NO_JQ }, () => {
  const both = [{ number: 7 }, { number: 8 }];
  const shared = runPassJob({
    pr: prJson(HEAD),
    runs: {
      "merge-card.yml": [wfRun({ id: 31, display_title: "merge-card: PR #8", pull_requests: both }), wfRun({ id: 21, display_title: "merge-card: PR #7", pull_requests: both })],
      "merge-card-comment.yml": [wfRun({ id: 32, event: "pull_request_target", display_title: "merge-card-comment: PR #8", pull_requests: both }), wfRun({ id: 22, event: "pull_request_target", display_title: "merge-card-comment: PR #7", pull_requests: both })],
    },
  });
  assert.deepEqual(shared.reruns, ["21", "22"]);
  assert.ok(shared.calls.some((c) => c.includes(`head_sha=${HEAD}`)));

  const fork = runPassJob({
    pr: prJson(HEAD),
    runs: { "merge-card.yml": [wfRun({ id: 41, display_title: "merge-card: PR #7", conclusion: "action_required" })] },
  });
  assert.deepEqual(fork.reruns, []);
  assert.match(fork.out, /awaits approval/);
});

test("R2-S3: the head is re-read just before each re-run, and a stale head is neither re-run nor allowed to cancel the new one", { skip: NO_JQ }, () => {
  const runs = {
    "merge-card.yml": [wfRun({ id: 21, display_title: "merge-card: PR #7" })],
    "merge-card-comment.yml": [wfRun({ id: 22, event: "pull_request_target", display_title: "merge-card-comment: PR #7" })],
  };
  // the PR moves from HEAD to OLD after the job's first read
  const moved = runPassJob({ pr: [prJson(HEAD), prJson(OLD)], runs });
  assert.deepEqual(moved.reruns, []);
  assert.match(moved.out, /moved/);
  assert.match(moved.out, /re-post/, "a pass names one sha: the message says to re-post it for the new head");
  assert.doesNotMatch(moved.out, /reads this pass/, "and never implies the old head's pass carries over");
  // R3-S3: a failed re-read is reported as a failure, not as a move
  const unread = runPassJob({ pr: [prJson(HEAD), null], runs });
  assert.deepEqual(unread.reruns, []);
  assert.match(unread.out, /could not re-read/);
  assert.doesNotMatch(unread.out, /moved/);
  // unmoved: one PR read up front, then one before each re-run, each just before its POST
  const steady = runPassJob({ pr: prJson(HEAD), runs });
  assert.deepEqual(steady.reruns, ["21", "22"]);
  const reads = steady.calls.map((c, i) => (/\/pulls\/7$/.test(c) ? i : -1)).filter((i) => i >= 0);
  const posts = steady.calls.map((c, i) => (c.includes("-X POST") ? i : -1)).filter((i) => i >= 0);
  assert.equal(reads.length, 3);
  for (const p of posts) assert.ok(reads.includes(p - 1), "the head is read immediately before every re-run");
});

test("R2-A1, R2-A2: the comment workflow and the enforcement map say what GitHub and the card do", () => {
  const sticky = readFileSync(new URL("../.github/workflows/merge-card-comment.yml", import.meta.url), "utf8");
  const header = sticky.split("\nname:")[0];
  assert.doesNotMatch(header, /no untrusted code runs/);
  assert.match(header, /pull_request_review[\s\S]*merge commit/);
  const map = readFileSync(new URL("../docs/docs/governance/delivery.mdx", import.meta.url), "utf8");
  const row = map.split("\n").find((l) => l.startsWith("| Merge bar — value + diff accepted"));
  assert.match(row, /commit bit/);
});

// ── RECEIPTS ARE THE GATE (founder, 12 Dec 2026): a marker grants only through the receipt it names ──

const rowWith = (kind, receipt, extra = "") => {
  RECEIPTS.r = receipt;
  return passRow(kind, [comment("maint", marker(kind, HEAD, "pass", `receipt=r${extra ? " " + extra : ""}`))], opts);
};

test("R1: a pass marker that names no receipt does not count (the #651 marker shape)", () => {
  const body = `<!-- vexa-pass:architecture sha=${HEAD} verdict=pass -->\nArchitecture pass: GO by non-author review.`;
  const row = passRow("architecture", [comment("maint", body)], opts);
  assert.equal(row.ok, false);
  assert.equal(row.state, "invalid");
  assert.match(row.why, /names no receipt/);
});

test("R1: a GO receipt for this PR and head, by another seat, passes the row and the row names it", () => {
  const row = rowWith("security", receiptFor());
  assert.equal(row.ok, true);
  assert.match(row.why, /receipt r \(posted by @maint\)/);
});

test("R1: refused when the receipt is missing, or the store cannot be read", () => {
  const row = passRow("architecture", [comment("maint", marker("architecture", HEAD, "pass", "receipt=nosuch"))], opts);
  assert.equal(row.ok, false);
  assert.match(row.why, /receipt nosuch is missing from the receipt store/);
  const nostore = passRow("architecture", [comment("maint", marker("architecture", HEAD, "pass"))], { head: HEAD, isMaintainer, pr: PR });
  assert.equal(nostore.ok, false);
  assert.match(nostore.why, /no receipt store/);
});

test("R1: refused when the verdict is not exactly GO", () => {
  for (const verdict of ["NO-GO", "go", "GO-with-conditions", undefined, null]) {
    const row = rowWith("architecture", receiptFor({ verdict }));
    assert.equal(row.ok, false, String(verdict));
    assert.match(row.why, /not GO/);
  }
});

test("R1: refused when the receipt's head is not the PR's head, or is not a full sha", () => {
  for (const head_sha of [OLD, HEAD.slice(0, 12), "", undefined, 1111]) {
    const row = rowWith("architecture", receiptFor({ head_sha }));
    assert.equal(row.ok, false, String(head_sha));
    assert.match(row.why, /not the head 1111111/);
  }
  assert.equal(rowWith("architecture", receiptFor({ head_sha: HEAD.toUpperCase() })).ok, true);
});

test("R1: refused when the receipt is for another PR (one head can sit on two PRs)", () => {
  for (const pr of ["o/r#4243", "o/other#4242", "o/r#42420", undefined]) {
    const row = rowWith("architecture", receiptFor({ pr }));
    assert.equal(row.ok, false, String(pr));
    assert.match(row.why, /not o\/r#4242/);
  }
});

test("R1: refused when the reviewer is the author's seat, or either is not named", () => {
  const cases = [
    [{ reviewer: "Packages seat (non-author)", author: "Packages · build and install" }, /author's seat/],
    [{ reviewer: "UI/UX · mocks and user flows", author: "UI" }, /author's seat/],
    [{ reviewer: "Core seat · #563 · non-author review", author: "core" }, /author's seat/],
    [{ reviewer: "Core", author: "Core" }, /author's seat/],
    [{ reviewer: "(non-author)", author: "UI" }, /author's seat/],
    [{ reviewer: "Core seat" , author: "" }, /names no author/],
    [{ reviewer: "Core seat", author: undefined }, /names no author .*judged as the author's own/],
    [{ reviewer: "", author: "UI" }, /names no reviewer/],
    [{ reviewer: ["Core"], author: "UI" }, /names no reviewer/],
  ];
  for (const [extra, why] of cases) {
    const r = receiptFor(extra);
    for (const k of Object.keys(extra)) if (extra[k] === undefined) delete r[k];
    const row = rowWith("architecture", r);
    assert.equal(row.ok, false, JSON.stringify(extra));
    assert.match(row.why, why, JSON.stringify(extra));
  }
});

test("R1: refused when the receipt is not a review.v1 object", () => {
  for (const r of [null, [], "GO", 7, { ...receiptFor(), schema: "vexa-merge/review.v0" }, (() => { const x = receiptFor(); delete x.schema; return x; })()]) {
    const row = rowWith("architecture", r);
    assert.equal(row.ok, false, JSON.stringify(r));
    assert.match(row.why, /is not a vexa-merge\/review\.v1 receipt/);
  }
});

test("R1: a receipt's own architecture/security field, when present, must say pass for that row", () => {
  const r = receiptFor({ architecture: "pass", security: "fail" });
  assert.equal(rowWith("architecture", r).ok, true);
  const sec = rowWith("security", r);
  assert.equal(sec.ok, false);
  assert.match(sec.why, /says security "fail", not pass/);
});

test("R1: a waiver grants only through a receipt as well", () => {
  const none = passRow("security", [comment("maint", `<!-- vexa-pass:security sha=${HEAD} verdict=waived waived-by=admin-person -->`)], opts);
  assert.equal(none.ok, false);
  assert.match(none.why, /names no receipt/);
  RECEIPTS.r = receiptFor({ verdict: "NO-GO" });
  assert.equal(passRow("security", [comment("maint", marker("security", HEAD, "waived", "waived-by=admin-person receipt=r"))], opts).ok, false);
});

test("R1: a comment can still take a pass away without a receipt; it can never grant one", () => {
  const thread = [comment("maint", marker("security", HEAD, "pass")), comment("admin-person", `<!-- vexa-pass:security sha=${HEAD} verdict=fail -->`)];
  const row = passRow("security", thread, opts);
  assert.equal(row.ok, false);
  assert.match(row.why, /verdict=fail/);
});

test("R1: receipt ids — the bare id, <id>.json or ~/vexa-desks/run/merge-receipts/<id>.json; nothing else", () => {
  assert.equal(gate.receiptId("Vexa-ai__vexa__2024"), "Vexa-ai__vexa__2024");
  assert.equal(gate.receiptId("Vexa-ai__vexa__2024.json"), "Vexa-ai__vexa__2024");
  assert.equal(gate.receiptId("~/vexa-desks/run/merge-receipts/DmitriyG228__vexa-brain__563.go-32400aeb.json"), "DmitriyG228__vexa-brain__563.go-32400aeb");
  for (const bad of ["", undefined, "/tmp/x.json", "../x", "a/b", "~/vexa-desks/run/merge-receipts/../x", "~/elsewhere/x.json", "-x", ".x", "a..b", "a b"])
    assert.equal(gate.receiptId(bad), null, String(bad));
  const row = passRow("architecture", [comment("maint", marker("architecture", HEAD, "pass", "receipt=../../secrets"))], opts);
  assert.equal(row.ok, false);
  assert.match(row.why, /not a receipt id/);
});

test("R1: seats", () => {
  assert.equal(gate.seat("Packages seat (non-author)"), "packages");
  assert.equal(gate.seat("Packages · build and install"), "packages");
  assert.equal(gate.seat("UI/UX · mocks and user flows · non-author review (UI/UX session)"), "ui/ux");
  assert.equal(gate.seat("Core seat · #563 · non-author review"), "core");
  assert.equal(gate.seat("  Speed   builder - x"), "speed builder");
});

test("R1: the store is read with its own token, raw, from RECEIPTS_REPO/RECEIPTS_DIR; unconfigured, it refuses", () => {
  const calls = [];
  const run = (args, env) => { calls.push({ args, env }); return JSON.stringify(receiptFor()); };
  const load = gate.storeLoader({ RECEIPTS_REPO: "DmitriyG228/vexa-receipts", RECEIPTS_TOKEN: "t0k" }, run);
  assert.deepEqual(load("x__y__1"), receiptFor());
  assert.deepEqual(calls[0].args, ["api", "-H", "Accept: application/vnd.github.raw+json", "repos/DmitriyG228/vexa-receipts/contents/merge-receipts/x__y__1.json"]);
  assert.deepEqual(calls[0].env, { GH_TOKEN: "t0k" });
  gate.storeLoader({ RECEIPTS_REPO: "a/b", RECEIPTS_TOKEN: "t", RECEIPTS_DIR: "r/m" }, run)("i");
  assert.equal(calls.at(-1).args[3], "repos/a/b/contents/r/m/i.json");
  for (const env of [{}, { RECEIPTS_REPO: "a/b" }, { RECEIPTS_TOKEN: "t" }, { RECEIPTS_REPO: "a/b/c", RECEIPTS_TOKEN: "t" }, { RECEIPTS_REPO: "a/b", RECEIPTS_TOKEN: "t", RECEIPTS_DIR: "../x" }])
    assert.throws(() => gate.storeLoader(env, run)("i"), /not configured/, JSON.stringify(env));
  assert.throws(() => gate.storeLoader({ RECEIPTS_REPO: "a/b", RECEIPTS_TOKEN: "t" }, () => "{not json")("i"), /is unparsable/);
  assert.throws(() => gate.storeLoader({ RECEIPTS_REPO: "a/b", RECEIPTS_TOKEN: "t" }, () => { throw new Error("HTTP 404"); })("i"), /is missing/);
});

test("R1: the card reads each named receipt once for both rows, and fails closed with no store configured", async () => {
  let reads = 0;
  const once = (id) => { reads++; return cardLoad(id); };
  const c = await gate.card(4242, { api: fakeApi({ head: HEAD, comments: [passes(HEAD)] }), expectedHead: HEAD, readClosing: () => [], loadReceipt: once });
  assert.equal(c.ok, true);
  assert.equal(reads, 1);
  const saved = { ...process.env };
  for (const k of ["RECEIPTS_REPO", "RECEIPTS_TOKEN", "RECEIPTS_DIR"]) delete process.env[k];
  try {
    const closed = await gate.card(4242, { api: fakeApi({ head: HEAD, comments: [passes(HEAD)] }), expectedHead: HEAD, readClosing: () => [] });
    assert.equal(closed.ok, false);
    assert.match(closed.architecture.why, /receipt store is not configured/);
    assert.match(closed.security.why, /receipt store is not configured/);
  } finally { Object.assign(process.env, saved); }
});

test("R1: both card workflows hand the script the receipt store from repo vars and a secret, nothing else", () => {
  for (const wf of ["merge-card.yml", "merge-card-comment.yml"]) {
    const y = readFileSync(new URL(`../.github/workflows/${wf}`, import.meta.url), "utf8");
    assert.match(y, /RECEIPTS_REPO: \$\{\{ vars\.VEXA_RECEIPTS_REPO \}\}/, wf);
    assert.match(y, /RECEIPTS_DIR: \$\{\{ vars\.VEXA_RECEIPTS_DIR \}\}/, wf);
    assert.match(y, /RECEIPTS_TOKEN: \$\{\{ secrets\.VEXA_RECEIPTS_TOKEN \}\}/, wf);
  }
});
