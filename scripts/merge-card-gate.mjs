// merge-card-gate — choke point 1 (the merge card), enforced. MAIN accepts a PR only when every row
// of its card is accepted (delivery constitution, merge bar): value, diff, acceptance (when the PR
// closes an issue), and the architecture and security passes:
//
//   • VALUE accepted  — the observation bundle is real. Runtime PRs: `value-fsm` (pr-value L3)
//     GREEN on the head sha — the automated value check is the whole row; no label is read (#1935).
//     Non-runtime PRs have no value-fsm leg and pass the row. Because `labeled` also re-triggers
//     value-fsm, its newest run on head is often still non-terminal when the card fires: the card
//     WAITS for a terminal verdict (success/failure) rather than reading an in-flight run as failure
//     (#655). A value-fsm that never settles within the wait budget stays not-mergeable — success
//     must be positively observed.
//   • DIFF accepted   — the code was reviewed. Either the PR author is a MAINTAINER (holds the
//     commit bit — a maintainer reviewing their own work is allowed; the mandatory-review rule is
//     the quality gate for CONTRIBUTOR PRs), OR a GitHub review APPROVAL from a NON-AUTHOR whose
//     commit_id == the PR head sha (a new push dismisses a stale approval — re-review required).
//   • ACCEPTANCE honest — `Closes` asserts the full acceptance table is delivered (#712). Every
//     issue the PR would auto-close (GraphQL closingIssuesReferences — the exact linkage GitHub
//     acts on at merge) must have NO undelivered legs in its Acceptance section; otherwise the
//     card grows a third ❌ row and blocks until the legs ship, are marked delivered with
//     evidence, or the link is re-filed as `Part of #N` (a plain reference closes nothing, so
//     the row disappears). Born of the #622/#623 incident: a merge keyword silently dropped a
//     live acceptance leg written as a plain bullet, not a checkbox — both shapes are parsed.
//   • ARCHITECTURE and SECURITY passes — required on EVERY PR (docs and CI included), one row each.
//     A row is ✅ only when a PR comment from an account with write or admin on the repo (the same
//     maintainer check DIFF uses) carries a marker for the head sha the card is judging (THE HEAD,
//     below):
//
//       <!-- vexa-pass:architecture sha=<full head sha> verdict=pass receipt=<receipt id> -->
//       <!-- vexa-pass:security sha=<full head sha> verdict=pass receipt=<receipt id> -->
//
//     RECEIPTS ARE THE GATE (founder, 12 Dec 2026). Every agent session posts as the same maintainer
//     account, so a marker cannot say who reviewed. A `pass` (or `waived`) marker counts only when it
//     names its review receipt, `receipt=<id>` (the receipt's file name, or `~/vexa-desks/run/
//     merge-receipts/<id>.json`), and the card loads that receipt from the private receipt store
//     (RECEIPTS_REPO / RECEIPTS_DIR, read with RECEIPTS_TOKEN; never from this repo or the comment)
//     and it holds: schema vexa-merge/review.v1; `pr` is exactly <this repo>#<this PR>; `verdict` is
//     exactly GO; `head_sha` is the head the card judges; `reviewer` and `author` are both named,
//     neither contains the other and they are not the same seat (the words before the first «·»,
//     «(», «,», «#» or « - », less a trailing «seat», case ignored). A receipt with no `author` is
//     judged as the author's own and refused: the reviewer re-issues it with the author named. When
//     the receipt carries an `architecture` or `security` field, the row of that kind needs it to be
//     "pass". A missing store, a missing or unparsable receipt, or any of the above fails the row.
//     The comment's own text grants nothing: it only says where the receipt is. A comment can still
//     take a pass AWAY (a newer `verdict=fail` marker needs no receipt).
//
//     MARKERS LEAD THE COMMENT. A marker counts only in the comment's leading lines: from the first
//     line on, each line starting at column 0 with `<!--` and closing `-->` on the same line, blank
//     lines allowed between them. GitHub always hides those lines, and nothing above them can open
//     code. Nothing after the first other line counts, so a marker in prose, code, a quote or a
//     list never does; the card does not try to read Markdown. A comment that leads with its
//     marker may quote others below it. A maintainer's marker for the head that stands only below
//     a comment's leading lines, if it is the newest marker for the head, fails the row and says
//     it must be the first line of the comment: placement can take a pass away, never grant one.
//
//     `verdict=waived` also clears the row, but only when the same marker carries
//     `waived-by=<login>` naming an account with write or admin; the card shows the waiver as
//     recorded by the commenter and names that account. Bound to the head: a marker for any
//     other sha does not count (a new push needs a new pass), and the row says which sha the pass on
//     record was for. When several maintainer markers name the head, the newest wins, so a later
//     `verdict=fail` supersedes an earlier pass. Only issue comments are read (not review bodies),
//     the newest COMMENT_PAGES × 100 of them: on a longer thread a pass older than that window does
//     not count and must be re-posted. The card's own sticky comment, a bot's, never counts; it is
//     skipped by its author, so a maintainer's verdict that mentions the card marker still counts.
//
//     SECURITY FINDINGS STAY PRIVATE. The marker and its comment carry only the verdict, a finding
//     count (`findings=<n>`, optional) and the sha — never a finding, a path, a payload or an
//     exploit. The findings themselves stay in the private channel SECURITY.md describes until
//     fixed and released (coordinated disclosure); this repo is public and so is every PR comment.
//
// THE HEAD. Every row is judged against one sha: the commit the check is posted for. A
// pull_request or pull_request_review run passes the event's head as HEAD_SHA; if the PR has moved
// on by the time the run reads it, the card fails without judging (the run for the new head
// decides). A merge_group run posts on the group commit, which is not a PR head, so it judges the
// PR's head as queued: a push takes a PR out of the queue, so the head it reads is the one queued.
//
// This is a required status check on `main` (added to branch protection alongside `gates`). It
// runs on pull_request + pull_request_review (PR-entry) and on merge_group (the queue re-check,
// where the PR number is parsed from the queue ref). A red merge-card blocks the merge with a
// plain-language card of exactly what's missing. A comment does not trigger this check, so a pass
// takes effect through merge-card-pass.yml, which RE-RUNS the PR's newest merge-card run on the
// head. A comment-triggered workflow could instead publish a check run on the head itself, as
// contribution-rights.yml does; re-running keeps merge-card.yml the only writer of the `merge-card`
// check (P23).
//
// The workflow checks out `main` for every PR, so this file judges PRs into every base branch.
// Whether a red card BLOCKS a merge is a property of the base branch's protection, not of this
// script: on an unprotected base the card renders and the merge is not gated.
//
// Inputs (env): GITHUB_REPOSITORY; PR_NUMBERS (space-separated) OR MERGE_GROUP_REF to parse;
// HEAD_SHA, the head the check is posted for (set on pull_request events, empty in merge_group); and
// the receipt store: RECEIPTS_REPO (owner/name, private), RECEIPTS_DIR (default merge-receipts) and
// RECEIPTS_TOKEN (read-only contents on that repo). Without the store every pass row fails closed.
// Exit 0 = every named PR's card is satisfied; 1 = one or more not; 2 = usage/nothing to check.

import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";

const REPO = process.env.GITHUB_REPOSITORY;
const IS_MAIN = import.meta.url === pathToFileURL(process.argv[1] || "").href;
if (IS_MAIN && !REPO) { console.error("merge-card-gate: GITHUB_REPOSITORY required"); process.exit(2); }

const RUNTIME_PREFIXES = ["core/", "clients/terminal/", "deploy/compose/", "deploy/lite/", "libs/"];
const RUNTIME_FILES = ["package.json", "pnpm-lock.yaml"];

// Every API call is an argv to `gh`, never a shell string: logins read from comments reach it.
function gh(args, env = null) {
  let last;
  for (let i = 0; i < 3; i++) {
    try { return execFileSync("gh", args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], ...(env ? { env: { ...process.env, ...env } } : {}) }); }
    catch (e) { last = e; }
  }
  throw last;
}
const ghj = (path) => JSON.parse(gh(["api", path]));

// Resolve the PR number(s) to check.
function prNumbers() {
  const explicit = (process.env.PR_NUMBERS || "").trim();
  if (explicit) return [...new Set(explicit.split(/\s+/).map(Number).filter(Boolean))];
  const ref = process.env.MERGE_GROUP_REF || "";
  // gh-readonly-queue/main/pr-620-<sha>  (a merge group can stack several)
  return [...new Set([...ref.matchAll(/pr-(\d+)-/g)].map((m) => +m[1]))];
}

function touchesRuntime(num, api = ghj) {
  for (let page = 1; page <= 10; page++) {
    const files = api(`repos/${REPO}/pulls/${num}/files?per_page=100&page=${page}`);
    for (const f of files) {
      const p = f.filename;
      if (RUNTIME_FILES.includes(p) || RUNTIME_PREFIXES.some((pre) => p.startsWith(pre))) return true;
    }
    if (files.length < 100) break;
  }
  return false;
}

// value-fsm is a live sibling check: `labeled` (which triggers merge-card) also re-triggers
// value-fsm, so the head sha's newest value-fsm run is frequently still `queued`/`in_progress`
// when merge-card evaluates. A non-terminal run has `conclusion === null` — it is NOT a failure,
// it simply has no verdict yet. Collapsing it into "failure" (the old bug) red-cards a PR whose
// value-fsm is on its way to green. The verdict is therefore FOUR-state:
//
//   "absent"   — no value-fsm run on this sha at all
//   "pending"  — newest run exists but is non-terminal (queued|in_progress; conclusion === null)
//   "success"  — newest run completed with conclusion "success"
//   "failure"  — newest run completed with any other conclusion (failure|cancelled|timed_out|…)
//
// Pure over a raw check-runs array so it is unit-testable against fixtures.
export function verdictFromRuns(runs) {
  const vf = (runs || []).filter((r) => r.name === "value-fsm");
  if (!vf.length) return "absent";
  vf.sort((a, b) => new Date(b.started_at || 0) - new Date(a.started_at || 0));
  const top = vf[0];
  if (top.status && top.status !== "completed") return "pending"; // queued | in_progress
  if (top.conclusion == null) return "pending";                   // completed-but-verdictless: treat as not-yet-terminal
  return top.conclusion === "success" ? "success" : "failure";
}

function readValueFsmRuns(sha, api = ghj) {
  return api(`repos/${REPO}/commits/${sha}/check-runs?per_page=100`).check_runs || [];
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Wait for value-fsm to reach a TERMINAL verdict on `sha` instead of sampling it once mid-run.
// Polls the newest run's verdict; on "pending" it backs off and re-reads, up to `attempts` reads
// within the job budget. Removes the race entirely: a value-fsm still running when the card fires
// is waited out to its real success/failure. If it never settles within the budget the verdict
// stays "pending" (or "absent") and the caller red-cards it LOUDLY — a non-terminal check is never
// silently accepted, so the invariant holds: success must be positively observed. Injected read/sleep make it unit-testable without the network or real clock.
export async function waitForTerminalValueFsm(
  sha,
  { read = readValueFsmRuns, wait = sleep, attempts = 20, delayMs = 15000 } = {},
) {
  let verdict = "absent";
  for (let i = 0; i < attempts; i++) {
    verdict = verdictFromRuns(read(sha));
    // "absent" and "pending" are both non-terminal: `labeled` also re-triggers value-fsm, so on a
    // runtime PR the run may not have registered (absent) or may still be running (pending) when
    // the card fires. Only success/failure are settled reads.
    if (verdict === "success" || verdict === "failure") return verdict;
    if (i < attempts - 1) await wait(delayMs);
  }
  return verdict; // still absent/pending after the budget — caller treats non-success as not-mergeable
}

// Is the PR author a MAINTAINER — i.e. holds the commit bit (push access to this repo)? A
// maintainer's own PR does not require a separate non-author review: the mandatory-review rule is
// the quality gate for CONTRIBUTOR PRs, not for a maintainer reviewing their own work (D-R0 — a
// maintainer's exclusive authorities are the ready-stamp and the merge).
function authorIsMaintainer(login, api = ghj) {
  if (!login) return false;
  try {
    const p = api(`repos/${REPO}/collaborators/${login}/permission`);
    return p.permission === "admin" || p.permission === "write"; // admin/maintain/write = has the commit bit
  } catch { return false; }
}

// DIFF accepted when EITHER the author is a maintainer (self-review, above) OR a fresh, non-author
// APPROVED review exists: the reviewer's latest review is APPROVED and was submitted against the
// head the card is judging (a later push moves the head and invalidates the approval).
function diffAccepted(pr, head, api = ghj) {
  const author = pr.user?.login;
  if (authorIsMaintainer(author, api)) return { ok: true, maintainer: true };
  const reviews = api(`repos/${REPO}/pulls/${pr.number}/reviews?per_page=100`);
  const latestByUser = new Map();
  for (const r of reviews) {
    if (!["APPROVED", "CHANGES_REQUESTED", "DISMISSED"].includes(r.state)) continue; // ignore COMMENTED
    latestByUser.set(r.user?.login, r);
  }
  for (const [login, r] of latestByUser) {
    if (login && login !== author && r.state === "APPROVED" && r.commit_id === head) return { ok: true, by: login };
  }
  return { ok: false };
}

// The Acceptance SECTION of an issue body: from the first heading matching /acceptance/i to the
// next heading of the same or higher level (the D10 house shape). Everything outside it — plan
// checklists, design bullets — is ignored, so an unchecked box elsewhere never trips the row.
function acceptanceSection(body) {
  const lines = (body || "").split(/\r?\n/);
  let start = -1, level = 0;
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/^(#{1,6})\s+(.*)/);
    if (m && /acceptance/i.test(m[2])) { start = i + 1; level = m[1].length; break; }
  }
  if (start < 0) return "";
  let end = lines.length;
  for (let i = start; i < lines.length; i++) {
    const m = lines[i].match(/^(#{1,6})\s/);
    if (m && m[1].length <= level) { end = i; break; }
  }
  return lines.slice(start, end).join("\n");
}

// Count the UNDELIVERED legs in an issue body's Acceptance section — both house shapes (#712):
//
//   • checkbox shape — the section contains task-list items: every `- [ ]` is an open leg.
//   • legacy bullet shape (the real #622) — NO task-list items: every top-level list item
//     WITHOUT a delivered marker (trailing ✅ or `[x]`) is an open leg. A naive `- [ ]` count
//     scores this shape "0 unchecked" and lets the close through — exactly the #623 incident.
//
// Pure over the raw body string so it is unit-testable against fixtures.
export function openAcceptanceLegs(body) {
  const section = acceptanceSection(body);
  if (!section) return 0;
  if (/^\s*[-*+] \[[ xX]\]/m.test(section)) return (section.match(/^\s*[-*+] \[ \]/gm) || []).length;
  // Bullet shape: fold indented continuation lines into their item so a wrapped bullet's
  // trailing marker still counts; prose paragraphs between/after items are not legs.
  let open = 0, item = null;
  const close = () => { if (item != null && !/(?:✅|\[x\])\s*$/i.test(item.trim())) open++; item = null; };
  for (const line of section.split("\n")) {
    if (/^[-*+]\s+/.test(line)) { close(); item = line; }
    else if (item != null && /^\s+\S/.test(line)) item += " " + line.trim();
    else close();
  }
  close();
  return open;
}

// The ACCEPTANCE row, pure over the PR's closing issues [{number, body}]. Returns null when the
// PR closes nothing (a `Part of #N` reference is not a closing keyword — the row is absent), else
// the row: ✅ only when EVERY closing issue's acceptance legs are all delivered.
export function acceptanceFromIssues(issues) {
  if (!issues || !issues.length) return null;
  const red = [];
  for (const it of issues) {
    const open = openAcceptanceLegs(it.body);
    if (open > 0)
      red.push(`issue #${it.number} has ${open} undelivered acceptance leg(s) — deliver them, mark them delivered with evidence on the issue, or re-link as Part of #${it.number}`);
  }
  if (red.length) return { ok: false, why: red.join("; ") };
  return { ok: true, why: `every acceptance leg delivered on ${issues.map((i) => "#" + i.number).join(", ")}` };
}

// The PR's closing issues via GraphQL closingIssuesReferences — the same linkage GitHub acts on
// at merge, so the row inspects exactly what the keyword will do. Injected into card() so the
// verdict path stays offline-testable (the verdictFromRuns pattern).
function readClosingIssues(num) {
  const [owner, name] = REPO.split("/");
  const query =
    "query($owner:String!,$name:String!,$num:Int!){repository(owner:$owner,name:$name){pullRequest(number:$num){closingIssuesReferences(first:50){nodes{number body}}}}}";
  const out = gh(["api", "graphql", "-f", `query=${query}`, "-F", `owner=${owner}`, "-F", `name=${name}`, "-F", `num=${num}`]);
  return JSON.parse(out).data.repository.pullRequest.closingIssuesReferences.nodes || [];
}

// ── ARCHITECTURE and SECURITY passes ────────────────────────────────────────────────────────────

// The sticky card's marker. merge-card-comment.yml finds its own comment by this exact string.
export const CARD_MARKER = "<!-- merge-card -->";
const FULL_SHA = /^[0-9a-f]{40}$/i;
// A GitHub login: letters, digits and single inner hyphens, at most 39 characters.
const LOGIN = /^[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,38}$/i;
const short = (sha) => String(sha || "").slice(0, 7);
// How many pages of 100 comments the card reads, newest first.
export const COMMENT_PAGES = 10;

const MARKER = /<!--\s*vexa-pass:([a-z][a-z-]*)\s([\s\S]*?)-->/gi;

function parseMarkers(text) {
  const out = [];
  for (const m of String(text || "").matchAll(MARKER)) {
    const fields = {};
    for (const f of m[2].matchAll(/([a-z][a-z-]*)=([^\s<>]+)/gi)) fields[f[1].toLowerCase()] = f[2];
    if (!fields.sha || !fields.verdict) continue;
    out.push({ kind: m[1].toLowerCase(), sha: fields.sha, verdict: fields.verdict.toLowerCase(), fields });
  }
  return out;
}

// A comment's leading lines (MARKERS LEAD THE COMMENT, above): from the first line, each line
// starting at column 0 with `<!--` and closing `-->` on the same line, blank lines allowed between
// them; the run ends at the first other line. Each such line is a complete HTML block that nothing
// above it can turn into code, so GitHub always hides it. Checked with string tests on one line
// at a time, not a regex over the body: the card never filters HTML, it only finds where a
// comment's leading lines end.
function isLeadingComment(line) {
  let end = line.length;
  while (end > 0 && (line[end - 1] === " " || line[end - 1] === "\t")) end--;
  const text = line.slice(0, end);
  return text.length >= 7 && text.startsWith("<!--") && text.endsWith("-->");
}

function leadingLines(body) {
  const out = [];
  for (const line of String(body || "").replace(/\r\n?/g, "\n").split("\n")) {
    if (!line.trim()) continue;
    if (!isLeadingComment(line)) break;
    out.push(line);
  }
  return out;
}

// Every `<!-- vexa-pass:<kind> key=value … -->` marker in a comment's leading lines, in order.
// Fields are whitespace-separated key=value tokens; a marker without a sha or a verdict is not a
// marker. Pure over the raw body so it is unit-testable.
export function passMarkers(body) {
  return leadingLines(body).flatMap(parseMarkers);
}

// The `waived-by=<login>` field of one marker, as a login (leading `@` optional), or null when the
// marker names none or names something that is not a GitHub login. Never read from the rest of
// the comment, so a waiver covers only the marker it sits in.
function waiverLogin(fields) {
  const who = String(fields["waived-by"] || "").replace(/^@/, "");
  return LOGIN.test(who) ? who : null;
}

const howToPass = (kind) =>
  `a non-author reviewer writes a GO receipt for this head, and a maintainer (write or admin on the repo) posts a PR comment whose first line is \`<!-- vexa-pass:${kind} sha=<full head sha> verdict=pass receipt=<receipt id> -->\``;

// ── RECEIPTS ────────────────────────────────────────────────────────────────────────────────────

export const RECEIPT_SCHEMA = "vexa-merge/review.v1";
const RECEIPT_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$/;
const RECEIPT_HOME = "~/vexa-desks/run/merge-receipts/";
const REPO_NAME = /^[A-Za-z0-9][A-Za-z0-9-]{0,38}\/[A-Za-z0-9._-]{1,100}$/;

// The receipt id a marker's `receipt=` names, or null. Accepts the bare id, `<id>.json`, or
// `~/vexa-desks/run/merge-receipts/<id>.json`; nothing else (no other folder, no `..`).
export function receiptId(raw) {
  let s = String(raw || "");
  if (s.startsWith(RECEIPT_HOME)) s = s.slice(RECEIPT_HOME.length);
  if (s.endsWith(".json")) s = s.slice(0, -5);
  return RECEIPT_ID.test(s) && !s.includes("..") ? s : null;
}

// A seat: a receipt's reviewer or author, as the words before the first «·», «(», «,», «#» or
// « - », less a trailing «seat», lower-cased. "Packages seat (non-author)" and "Packages · build
// and install" are one seat.
export function seat(name) {
  const head = String(name || "").toLowerCase().split(/·|\(|,|#| - /)[0];
  return head.trim().replace(/\s+seat$/, "").trim().replace(/\s+/g, " ");
}

// Does this receipt make the marker count? Pure. `pr` is "<owner/repo>#<n>", `head` the full sha.
export function checkReceipt(r, { pr, head, kind }) {
  if (!r || typeof r !== "object" || Array.isArray(r) || r.schema !== RECEIPT_SCHEMA)
    return { ok: false, why: `is not a ${RECEIPT_SCHEMA} receipt` };
  if (r.pr !== pr) return { ok: false, why: `is for ${JSON.stringify(String(r.pr ?? "")).slice(0, 80)}, not ${pr}` };
  if (r.verdict !== "GO") return { ok: false, why: `says verdict ${JSON.stringify(r.verdict ?? null)}, not GO` };
  if (typeof r.head_sha !== "string" || !FULL_SHA.test(r.head_sha) || r.head_sha.toLowerCase() !== String(head).toLowerCase())
    return { ok: false, why: `reviewed ${short(r.head_sha)}, not the head ${short(head)} — review the new commits` };
  const rv = typeof r.reviewer === "string" ? r.reviewer.trim() : "";
  const au = typeof r.author === "string" ? r.author.trim() : "";
  if (!rv) return { ok: false, why: "names no reviewer" };
  if (!au) return { ok: false, why: "names no author (an older receipt without one is judged as the author's own: re-issue it with the author named)" };
  const lr = rv.toLowerCase(), la = au.toLowerCase();
  if (lr.includes(la) || la.includes(lr) || !seat(rv) || !seat(au) || seat(rv) === seat(au))
    return { ok: false, why: "names a reviewer in the author's seat" };
  if (kind in r && r[kind] !== "pass") return { ok: false, why: `says ${kind} ${JSON.stringify(r[kind])}, not pass` };
  return { ok: true };
}

// The store the card reads receipts from: a private repo, read with its own read-only token, never
// this repo's token and never the PR's tree. Returns (id) => the parsed receipt; throws when the
// store is not configured, the receipt is missing, or it is not JSON.
export function storeLoader(env = process.env, run = gh) {
  const repo = String(env.RECEIPTS_REPO || "").trim();
  const dir = String(env.RECEIPTS_DIR || "merge-receipts").trim().replace(/^\/+|\/+$/g, "");
  const token = String(env.RECEIPTS_TOKEN || "");
  return (id) => {
    if (!REPO_NAME.test(repo) || !token || !/^[A-Za-z0-9._-]+(\/[A-Za-z0-9._-]+)*$/.test(dir) || dir.split("/").includes(".."))
      throw new Error("the receipt store is not configured (RECEIPTS_REPO, RECEIPTS_TOKEN)");
    let raw;
    try {
      raw = run(["api", "-H", "Accept: application/vnd.github.raw+json", `repos/${repo}/contents/${dir}/${id}.json`], { GH_TOKEN: token });
    } catch { throw new Error("is missing from the receipt store"); }
    try { return JSON.parse(raw); } catch { throw new Error("is unparsable"); }
  };
}

const noStore = () => { throw new Error("cannot be read: the card was given no receipt store"); };

// The `pr` a receipt must name for PR <num> of this repo.
export const prRef = (num, repo = REPO) => `${repo}#${num}`;

// One pass row, pure over the PR's issue comments (the `repos/:repo/issues/:n/comments` shape, in
// API order = oldest first), an injected maintainer predicate and an injected receipt loader, so it
// has no network in its unit path. `truncated` says the comments are only the newest window of a
// longer thread. Returns { ok, state, why } where state is pass | waived | stale | invalid | missing.
export function passRow(kind, comments, { head, isMaintainer, truncated = false, pr = "", loadReceipt = noStore }) {
  const headSha = String(head || "").toLowerCase();
  const seen = []; // { by, sha, verdict, fields, placed } in thread order; placed=false: a marker for the head below the leading lines
  for (const c of comments || []) {
    // The card's own sticky comment is skipped by its author, a bot (as merge-card-comment.yml
    // finds it), never by what a comment says: a maintainer's verdict that quotes the card marker
    // still counts. No bot or app holds a pass anyway.
    if (c?.user?.type === "Bot") continue;
    const body = c?.body || "";
    const by = c?.user?.login;
    if (!by) continue;
    const placed = passMarkers(body).filter((mk) => mk.kind === kind);
    for (const mk of placed) seen.push({ ...mk, by, placed: true });
    // A marker for the head only below the leading lines (none of this kind for the head leads the
    // comment) is recorded as misplaced. A comment that leads with its verdict may quote others below.
    const onHead = (list) => list.filter((mk) => mk.kind === kind && mk.sha.toLowerCase() === headSha).length;
    if (!onHead(placed) && onHead(parseMarkers(body))) seen.push({ by, sha: headSha, verdict: null, fields: {}, placed: false });
  }
  const counted = seen.filter((s) => isMaintainer(s.by));
  const onHead = counted.filter((s) => s.sha.toLowerCase() === headSha);

  if (onHead.length) {
    const s = onHead[onHead.length - 1]; // newest maintainer verdict on head wins
    if (!s.placed) // misplaced and newest: it is no verdict, but it takes away any earlier pass
      return { ok: false, state: "invalid", why: `@${s.by}'s newest ${kind} marker for head ${short(head)} is not at the top of its comment, so it does not count — a marker must be the first line of the comment (markers may fill the first lines; nothing else may come before them)` };
    const count = /^\d+$/.test(s.fields.findings || "") ? ` (${s.fields.findings} finding${s.fields.findings === "1" ? "" : "s"})` : "";
    // RECEIPTS ARE THE GATE: a pass or a waiver grants only through the receipt it names.
    const receipt = () => {
      const id = receiptId(s.fields.receipt);
      if (!s.fields.receipt)
        return { ok: false, state: "invalid", why: `@${s.by}'s ${kind} marker on head ${short(head)} names no receipt — a marker counts only with \`receipt=<receipt id>\` naming a non-author GO receipt for this head` };
      if (!id)
        return { ok: false, state: "invalid", why: `@${s.by}'s ${kind} marker on head ${short(head)} names \`receipt=${s.fields.receipt}\`, which is not a receipt id` };
      let r;
      try { r = loadReceipt(id); }
      catch (e) { return { ok: false, state: "invalid", why: `receipt ${id} ${e.message} — the ${kind} marker on head ${short(head)} does not count` }; }
      const v = checkReceipt(r, { pr, head, kind });
      return v.ok ? { ok: true, id } : { ok: false, state: "invalid", why: `receipt ${id} ${v.why} — the ${kind} marker on head ${short(head)} does not count` };
    };
    if (s.verdict === "pass") {
      const rc = receipt();
      if (!rc.ok) return rc;
      return { ok: true, state: "pass", why: `pass on head ${short(head)}, receipt ${rc.id} (posted by @${s.by})${count}` };
    }
    if (s.verdict === "waived") {
      const named = s.fields["waived-by"];
      if (!named)
        return { ok: false, state: "invalid", why: `@${s.by} recorded \`verdict=waived\` on head ${short(head)} without a \`waived-by=\` field — a waiver counts only when its own marker names who waived it` };
      const who = waiverLogin(s.fields);
      if (!who || !isMaintainer(who))
        return { ok: false, state: "invalid", why: `@${s.by}'s waiver on head ${short(head)} names \`${named}\`, which is not an account with write or admin on the repo — \`waived-by=\` must name one` };
      const rc = receipt();
      if (!rc.ok) return rc;
      return { ok: true, state: "waived", why: `waived on head ${short(head)}: waiver recorded by @${s.by}, names @${who}, receipt ${rc.id}${count}` };
    }
    return { ok: false, state: "invalid", why: `the newest ${kind} pass on head ${short(head)} (by @${s.by}) is \`verdict=${s.verdict}\`${count} — only \`verdict=pass\`, or \`verdict=waived\` with \`waived-by=\`, clears this row` };
  }

  // Only the newest window of a long thread was read: an older pass may exist but cannot be
  // verified, so the row fails closed. A re-posted pass lands in the window.
  if (truncated)
    return { ok: false, state: "missing", why: `comment history too long to verify — re-post the pass (no ${kind} pass for head ${short(head)} among the newest ${COMMENT_PAGES * 100} comments); ${howToPass(kind)}` };

  if (counted.length) {
    const s = counted[counted.length - 1];
    if (!FULL_SHA.test(s.sha) && headSha.startsWith(s.sha.toLowerCase()))
      return { ok: false, state: "invalid", why: `@${s.by}'s ${kind} marker carries \`sha=${s.sha}\` — it must carry the full 40-character head sha (${head})` };
    return { ok: false, state: "stale", why: `${kind} pass on record is for ${short(s.sha)}, head is ${short(head)} — re-run the ${kind} pass on the current head; ${howToPass(kind)}` };
  }

  const strangers = [...new Set(seen.filter((s) => s.placed).map((s) => "@" + s.by))];
  const ignored = strangers.length ? ` (${strangers.join(", ")} posted a marker, which does not count — no write or admin on the repo)` : "";
  return { ok: false, state: "missing", why: `no ${kind} pass on head ${short(head)}${ignored} — ${howToPass(kind)}` };
}

// The PR's newest comments, oldest first, as { comments, truncated }. Reads newest first, because
// the newest marker on the head wins: start at the last page the PR's comment count names, read on
// while pages come back full (comments posted since the count was read), then read back until
// `maxPages` pages are held. `truncated` = older comments exist that were not read; passRow then
// fails a row that has no pass in the window, never one whose newest verdict is in it. A failed
// read throws and fails the card, like every other gating read in card().
export function readComments(num, total, { fetchPage = (page) => ghj(`repos/${REPO}/issues/${num}/comments?per_page=100&page=${page}`), maxPages = COMMENT_PAGES } = {}) {
  const got = new Map(); // page → its comments; an empty page past the end is not held
  let page = Math.max(1, Math.ceil((Number(total) || 0) / 100));
  for (;;) {
    const batch = fetchPage(page);
    if (batch.length) got.set(page, batch);
    if (batch.length < 100) break;
    if (got.size >= maxPages) throw new Error(`PR #${num} gained more than ${maxPages * 100} comments while the card read it`);
    page++;
  }
  const lowest = got.size ? Math.min(...got.keys()) : page;
  for (let p = lowest - 1; p >= 1 && got.size < maxPages; p--) got.set(p, fetchPage(p));
  const pages = [...got.keys()].sort((a, b) => a - b);
  return { comments: pages.flatMap((p) => got.get(p)), truncated: pages.length > 0 && pages[0] > 1 };
}

// The verdict, pure over the rows. Every row gates; ACCEPTANCE exists only when the PR carries a
// closing reference. The passes never buy another row, and no other row buys a pass.
export function cardOk({ valueOk, diffOk, acceptance, architecture, security }) {
  return Boolean(valueOk) && Boolean(diffOk) && (!acceptance || acceptance.ok) && Boolean(architecture?.ok) && Boolean(security?.ok);
}

// One PR's card. `expectedHead` is the sha the check is posted for (the event's head); when the
// PR's head has moved past it, nothing is judged. Without it (merge_group) the PR's head as queued
// is the binding. Every read goes through the injected `api`, so the card is testable offline.
export async function card(num, { api = ghj, expectedHead = "", readClosing = readClosingIssues, loadReceipt = storeLoader() } = {}) {
  const pr = api(`repos/${REPO}/pulls/${num}`);
  if (pr.draft) return { num, ok: true, skip: "draft" };
  const live = pr.head?.sha;
  if (expectedHead && String(expectedHead).toLowerCase() !== String(live || "").toLowerCase())
    return { num, ok: false, moved: { from: expectedHead, to: live } };
  const head = live;
  const runtime = touchesRuntime(num, api);
  // Only a runtime PR has a value-fsm leg, and only then do we pay the wait. A non-terminal
  // value-fsm is waited out to its real verdict rather than sampled once mid-run (the #655 race).
  const vf = runtime && head ? await waitForTerminalValueFsm(head, { read: (sha) => readValueFsmRuns(sha, api) }) : "absent";

  // VALUE
  let valueOk = false, valueWhy;
  if (runtime && vf === "success") { valueOk = true; valueWhy = "value-fsm green on head"; }
  else if (runtime && (vf === "pending" || vf === "absent"))
    valueWhy = `value-fsm did not reach a terminal verdict on head within the wait budget (still ${vf}) — value-fsm must be green`;
  else if (runtime) valueWhy = `value-fsm is ${vf} on head — value-fsm must be green`;
  else { valueOk = true; valueWhy = "non-runtime — no value-fsm leg"; }

  // DIFF
  const d = diffAccepted(pr, head, api);
  const diffWhy = d.ok
    ? (d.maintainer
        ? `maintainer self-review — @${pr.user?.login} holds the commit bit (no separate non-author review required)`
        : `approved by @${d.by} on head`)
    : "no non-author approval on the current head sha (a new push dismisses a stale approval)";

  // ACCEPTANCE — what would this merge auto-close, and is every closed issue fully delivered?
  const acceptance = acceptanceFromIssues(readClosing(num));

  // ARCHITECTURE + SECURITY — a maintainer's pass marker for THIS head sha, every PR. One comments
  // read and one permission lookup per distinct login serve both rows.
  const { comments, truncated } = readComments(num, pr.comments, {
    fetchPage: (page) => api(`repos/${REPO}/issues/${num}/comments?per_page=100&page=${page}`),
  });
  const perms = new Map();
  const isMaintainer = (login) => {
    if (!perms.has(login)) perms.set(login, authorIsMaintainer(login, api));
    return perms.get(login);
  };
  // One read per receipt id serves both rows (a failed read is remembered too).
  const receipts = new Map();
  const load = (id) => {
    if (!receipts.has(id)) { try { receipts.set(id, { r: loadReceipt(id) }); } catch (e) { receipts.set(id, { e }); } }
    const got = receipts.get(id);
    if (got.e) throw got.e;
    return got.r;
  };
  const pr_ = prRef(num);
  const architecture = passRow("architecture", comments, { head, isMaintainer, truncated, pr: pr_, loadReceipt: load });
  const security = passRow("security", comments, { head, isMaintainer, truncated, pr: pr_, loadReceipt: load });

  const rows = { valueOk, diffOk: d.ok, acceptance, architecture, security };
  return { num, ok: cardOk(rows), valueOk, valueWhy, diffOk: d.ok, diffWhy, acceptance, architecture, security };
}

// Render one PR's card as GitHub-flavoured markdown. The leading marker lets the sticky-comment
// workflow find and update its own comment in place. This same markdown feeds the check summary.
// A run whose head moved on renders WITHOUT the marker: it explains its red check, and the sticky
// workflow skips it, so it never overwrites the card the run for the new head writes.
export function renderCard(c) {
  if (c.moved)
    return `### 🃏 Merge card — #${c.num}\n\n**Not judged** — this run is for head ${short(c.moved.from)}, but the PR's head is now ${short(c.moved.to)}. The run for ${short(c.moved.to)} decides.`;
  if (c.skip) return `${CARD_MARKER}\n### 🃏 Merge card — #${c.num}\n\n_Skipped (${c.skip})._`;
  const row = (label, ok, why, mark = ok ? "✅" : "❌") => `| **${label}** | ${mark} | ${why} |`;
  const pass = (label, r) => row(label, r.ok, r.why, r.ok && r.state === "waived" ? "✅ waived" : undefined);
  const verdict = c.ok
    ? `**Ready to merge** — every row above is accepted.`
    : `**Not mergeable yet** — every row above must be accepted before merge (choke point 1). Fill in what's ❌ above, then this clears automatically.`;
  return [
    CARD_MARKER,
    `### 🃏 Merge card — #${c.num}`,
    ``,
    `| check | | what it needs |`,
    `|---|---|---|`,
    row("Value", c.valueOk, c.valueWhy),
    row("Diff", c.diffOk, c.diffWhy),
    // The row exists only when the PR carries a closing reference — `Part of #N` closes nothing.
    ...(c.acceptance ? [row("Acceptance", c.acceptance.ok, c.acceptance.why)] : []),
    // Every PR carries both pass rows; a card built without them renders them as missing (red),
    // never silently drops them.
    pass("Architecture", c.architecture || { ok: false, why: "architecture pass not evaluated" }),
    pass("Security", c.security || { ok: false, why: "security pass not evaluated" }),
    ``,
    verdict,
    ``,
    `<sub>How a PR reaches merge: [the merge bar](https://docs.vexa.ai/governance/delivery#integration-—-the-merge-bar).</sub>`,
  ].join("\n");
}

async function main() {
  const nums = prNumbers();
  if (!nums.length) { console.error("merge-card-gate: no PR number resolved from PR_NUMBERS / MERGE_GROUP_REF"); process.exit(2); }
  // The head the check is posted for: one PR's event head. Empty in merge_group (see THE HEAD).
  const expectedHead = nums.length === 1 ? (process.env.HEAD_SHA || "").trim() : "";

  let failed = 0;
  for (const num of nums) {
    let c;
    try { c = await card(num, { expectedHead }); }
    catch (e) { console.error(`::error ::merge-card #${num} — could not evaluate: ${e.message}`); failed++; continue; }
    console.log(renderCard(c));
    console.log("");
    if (!c.skip && !c.ok) failed++;
  }

  if (failed) {
    console.error(`::error ::merge-card — ${failed} PR(s) not mergeable: every card row must be accepted (choke point 1).`);
    process.exit(1);
  }
  console.log(`✓ merge-card — card accepted for: ${nums.map((n) => "#" + n).join(", ")}`);
}

if (IS_MAIN) main();
