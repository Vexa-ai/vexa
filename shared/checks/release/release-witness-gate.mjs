// release-witness-gate — guarantee line 7, enforced: a stable version carries either a person's signed
// account of using it, or a named run in its place, and then its public page says that no person has tried
// it. The receipt is the auditable EVIDENCE artifact; the hard human gate
// is the `release-promote` Environment's required reviewer (a CI file cannot forge an approval).
// This gate refuses to let promote proceed unless a well-formed, version-matched receipt
// for exactly this release is committed at shared/docs/releases/<version>/witness.json.
//
// A person's receipt is GENERATED FROM THE BATCH (shared/checks/release/release-witness-script.mjs) so EVERY PR's
// value is one accounted-for entry — no value can be silently skipped. The human then resolves every
// entry: a user-visible value is WALKED live (witnessed:true + observation); a backend/ci value is
// witnessed BY PROXY (its named test/gate evidence). Promote is blocked until every value in the batch is
// resolved and the pass is signed.
//
// A receipt with `run` names a run instead: { url, finished_at, showed[], not_shown[] }. It holds none of a
// person's fields, so a run can never pass for a signature. GitHub is asked about it: the run ended green on the
// commit that candidate-images.json names, and a release already public begins with the page text.
//
// Inputs (env): RELEASE_VERSION (vX.Y.Z); for a named run also `gh` with GH_TOKEN (actions: read).
// Exit 0 = valid; 1 = missing, incomplete or untrue; 2 = usage; 3 = no verdict: GitHub could not be read.
// --page prints only what the public page of a version with a named run must say; nothing for a signed one.

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const IS_MAIN = import.meta.url === pathToFileURL(process.argv[1] || "").href;

const nonEmpty = (v) => typeof v === "string" && v.trim().length > 0;
const placeholder = (v) => /^NAME THE PROOF|^LIVE —/i.test((v || "").trim());

// Any `sha256:` in the deployment fields must carry the FULL 64-hex digest. The deployment field's
// whole job is pinning WHICH BYTES the human witnessed — a truncated prefix (v0.12.10 shipped
// `sha256:a3128453…`, #713) is only evidence after a registry lookup, which is not what a
// guarantee-line-7 artifact is for. A shorter hex run, or a full run trailed by `…`/`...`, fails.
function checkDigests(field, s, errs) {
  const re = /sha256:([0-9a-fA-F]*)/g;
  let m;
  while ((m = re.exec(s))) {
    const rest = s.slice(m.index + m[0].length);
    if (m[1].length !== 64 || /^(…|\.\.\.)/.test(rest))
      errs.push(`${field}: truncated image digest "${m[0].slice(0, 20)}…" — record the FULL 64-hex sha256 (the receipt pins the witnessed bytes; evidence must not need a registry lookup)`);
  }
}
function checkDigestFields(field, v, errs) {
  if (typeof v === "string") checkDigests(field, v, errs);
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) checkDigestFields(`${field}.${k}`, x, errs);
}

const NO_PERSON = "No person has tried this build.";
const PERSON_FIELDS = ["witnessed_by", "witnessed_at", "deployment", "witness_deployment", "values", "signed_off"];

function runErrors(r) {
  const errs = PERSON_FIELDS.filter((k) => k in r).map((k) => `${k} stands beside run — a named run is not a person's account; keep one of the two`);
  const run = r.run && typeof r.run === "object" ? r.run : {};
  if (!/^https:\/\/github\.com\/Vexa-ai\/vexa\/actions\/runs\/\d+$/.test(run.url || "")) errs.push("run.url is not the address of a run of github.com/Vexa-ai/vexa — its log must be open to every reader");
  if (!/^\d{4}-\d{2}-\d{2}/.test(run.finished_at || "")) errs.push("run.finished_at is not an ISO date");
  for (const k of ["showed", "not_shown"])
    if (!Array.isArray(run[k]) || !run[k].length || !run[k].every(nonEmpty)) errs.push(`run.${k} is empty — say what the run ${k === "showed" ? "showed" : "did not show"}`);
  return errs;
}

// What the public page says first when a run stands in for the person. The sentence is written here, not in the receipt.
export function pageText(r) {
  if (!r.run) return "";
  const list = (items) => items.map((x) => `- ${x}`).join("\n");
  return `**${NO_PERSON}** In place of a person's signed account stands [one run of our tests](${r.run.url}) on ${r.candidate}, finished ${r.run.finished_at}.\n\n` +
    `It showed:\n${list(r.run.showed)}\n\nIt did not show:\n${list(r.run.not_shown)}\n`;
}

// map: the version's candidate-images.json; run: the API's answer for the named run
export function runTruth(r, map, run) {
  const errs = [];
  if (map.candidate_tag !== r.candidate) errs.push(`candidate ${r.candidate} is not the one candidate-images.json names (${map.candidate_tag})`);
  if (run.status !== "completed" || run.conclusion !== "success") errs.push(`the named run is not green: ${run.conclusion || run.status}`);
  if (!run.head_sha || run.head_sha !== map.validation_source) errs.push(`the named run is on ${run.head_sha}, the candidate's images on ${map.validation_source}`);
  return errs;
}

// body: the text of the public release; null when the version has no public release yet
export function pageErrors(r, body) {
  const first = (text) => text.split(/\r?\n/)[0];
  if (body === null || first(body) === first(pageText(r))) return [];
  return [`the public page does not begin with «${NO_PERSON}» and the named run`];
}

// Pure receipt validation (no fs/env) — the RED/GREEN self-test surface (release-witness-gate.test.mjs).
// Returns { errs, coverage }; coverage is non-null only when the values scan ran clean (the CLI's
// coverage line prints exactly then, as before).
export function validateReceipt(r, version) {
  const errs = [];

  if (r.version !== version) errs.push(`version "${r.version}" ≠ release ${version}`);
  // The receipt names the CANDIDATE whose bytes were walked. That is either the release itself
  // (witnessed after publish) or one of its candidates, `<version>-rc.N` — and a candidate is not
  // a different artifact: `release-images`' stable publish COPIES the witnessed candidate's
  // descriptors ("publish exact witnessed candidate as stable"), it never rebuilds. Demanding
  // candidate === version made the gate unsatisfiable before promote, since :<version> does not
  // exist until promote publishes it; v0.12.23 shipped `v0.12.23-rc.18` here and would fail this
  // check today. What must never pass is a candidate of a DIFFERENT release.
  if (r.candidate !== version && !String(r.candidate || "").startsWith(`${version}-`)) {
    errs.push(
      `candidate "${r.candidate}" is not ${version} nor a ${version}-rc — the receipt must witness ` +
      `the bytes published as :${version} (the stable publish copies the witnessed candidate)`,
    );
  }
  if ("run" in r) return { errs: [...errs, ...runErrors(r)], coverage: null };
  if (!nonEmpty(r.witnessed_by)) errs.push("witnessed_by is empty — name the human who ran the pass");
  if (!nonEmpty(r.witnessed_at)) errs.push("witnessed_at is empty — ISO date of the pass");
  if (!nonEmpty(r.deployment)) errs.push("deployment is empty — which install shape was witnessed (compose|lite|helm)");
  checkDigestFields("deployment", r.deployment, errs);
  checkDigestFields("witness_deployment", r.witness_deployment, errs);

  // D-L4, enforced at the receipt: the human walks a DELIVERED deployment — provisioned,
  // pre-validated, and instrumented by the agent — never a setup recipe. A receipt with no
  // delivered-deployment record means the human was handed homework, not a URL.
  const wd = r.witness_deployment;
  if (!wd || typeof wd !== "object") {
    errs.push("witness_deployment is missing — the witness walks a DELIVERED deployment: record {url, provisioned_by, prevalidated[]} (D-L4: the human receives a URL, never a setup recipe)");
  } else {
    if (!nonEmpty(wd.url)) errs.push("witness_deployment.url is empty — the UI URL the human actually walked");
    if (!nonEmpty(wd.provisioned_by)) errs.push("witness_deployment.provisioned_by is empty — who/what stood the deployment up");
    if (!Array.isArray(wd.prevalidated) || wd.prevalidated.length === 0 || !wd.prevalidated.every(nonEmpty))
      errs.push("witness_deployment.prevalidated is empty — name the autonomous checks that passed before handover (health, UI, auth, STT)");
  }

  let coverage = null;
  if (!Array.isArray(r.values) || r.values.length === 0) {
    errs.push("values is empty — the receipt must account for every batch PR (regenerate with release-witness-script.mjs)");
  } else {
    let live = 0, proxy = 0;
    for (const v of r.values) {
      const id = `#${v.pr || "?"} (${(v.title || "").slice(0, 50)})`;
      if (v.witnessed === "by-proxy") {
        proxy++;
        if (!nonEmpty(v.evidence) || placeholder(v.evidence)) errs.push(`${id}: by-proxy but evidence not named — name the test/leg/gate that proves it`);
      } else {
        live++;
        if (v.witnessed !== true) errs.push(`${id}: user-visible value NOT witnessed — walk it live and set witnessed:true (or convert to by-proxy with named evidence)`);
        if (!nonEmpty(v.observation)) errs.push(`${id}: no observation recorded — state what you actually saw`);
        if (!nonEmpty(v.pass) || placeholder(v.pass)) errs.push(`${id}: pass criterion not filled — what counted as a pass`);
      }
    }
    if (!errs.length) coverage = { total: r.values.length, live, proxy };
  }

  if (r.signed_off !== true) errs.push("signed_off is not true — the human has not signed the pass");

  return { errs, coverage };
}

const REPO = "repos/Vexa-ai/vexa";
const gh = (path, jq) => JSON.parse(execFileSync("gh", ["api", `${REPO}/${path}`, "--jq", jq], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }));
function publicBody(version) {
  try { return gh(`releases/tags/${version}`, "{body}").body ?? ""; }
  catch (e) { if (/HTTP 404/.test(String(e.stderr))) return null; throw e; }
}

function main() {
  const VERSION = process.env.RELEASE_VERSION;
  if (!VERSION) { console.error("release-witness-gate: RELEASE_VERSION is required"); process.exit(2); }

  const path = `shared/docs/releases/${VERSION}/witness.json`;
  const fail = (lines) => {
    console.error(`::error ::release-witness-gate — ${VERSION} has neither a complete account of a person nor a named run that holds. Promote blocked (guarantee line 7).`);
    for (const l of lines) console.error("   " + l);
    process.exit(1);
  };

  if (!existsSync(path)) {
    fail([
      `no witness receipt at ${path}. Generate it from the batch, then witness + sign:`,
      `   RELEASE_VERSION=${VERSION} GITHUB_REPOSITORY=<owner/repo> node shared/checks/release/release-witness-script.mjs > ${path}`,
      "It lists EVERY batch PR. Walk each user-visible value live (set witnessed:true + observation);",
      "each backend/ci value is by-proxy (its named evidence). Fill witnessed_by/at/deployment,",
      "set signed_off:true, commit. The promote Environment approval is the second half of the gate.",
      "With no person's account, name a run instead (shared/docs/releases/README.md, «A named run»).",
    ]);
  }

  let r;
  try { r = JSON.parse(readFileSync(path, "utf8")); }
  catch (e) { fail([`${path} is not valid JSON — ${e.message}`]); }

  const { errs, coverage } = validateReceipt(r, VERSION);
  if (coverage) console.error(`  coverage: ${coverage.total} value(s) — ${coverage.live} walked live, ${coverage.proxy} by-proxy.`);

  if (errs.length) fail([`${path} does not hold:`, ...errs]);

  if (process.argv.includes("--page")) { process.stdout.write(pageText(r)); return; }
  if (r.run) {
    let untrue;
    try {
      const map = JSON.parse(readFileSync(`shared/docs/releases/${VERSION}/candidate-images.json`, "utf8"));
      untrue = [...runTruth(r, map, gh(`actions/runs/${r.run.url.split("/").pop()}`, "{status, conclusion, head_sha}")), ...pageErrors(r, publicBody(VERSION))];
    } catch (e) {
      console.error(`::error ::release-witness-gate — no verdict on the named run of ${VERSION}: ${String(e.stderr || e.message).trim().split("\n")[0]}`);
      process.exit(3);
    }
    if (untrue.length) fail(untrue);
    console.log(`✓ release-witness-gate — ${VERSION}: no person has tried it; a named run stands in, green on the candidate's commit: ${r.run.url}\n\n${pageText(r)}`);
    return;
  }
  console.log(`✓ release-witness-gate — ${VERSION} witnessed by ${r.witnessed_by} on ${r.witnessed_at} (${r.deployment}); all ${r.values.length} batch value(s) resolved.`);
  console.log("  (the receipt is the evidence; the Environment approval on this job is the human gate.)");
}

if (IS_MAIN) main();
