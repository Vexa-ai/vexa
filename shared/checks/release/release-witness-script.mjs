// release-witness-script — generate the witness script for a release FROM ITS BATCH, every time.
//
// The constitution's ship bar says "the release generates a witness script from the batch". This
// enforces exactly that: it enumerates every PR merged since the previous release tag, classifies
// each by what it touches (user-visible + platform / backend / ci-governance), auto-names the
// machine evidence (the test files + gates the PR added), and writes a witness.json where EVERY
// batch PR is one accounted-for entry. No value can be silently skipped — the entry exists whether
// or not a human remembers it.
//
//   • user-visible  → a live step the human must walk (stub step + pass, filled by the witness);
//                     `witnessed:false` until signed.
//   • backend / ci  → witnessed BY PROXY; `evidence` is the named test/gate the PR shipped.
//
// The human then walks the user-visible steps, records each observation, sets witnessed:true, fills
// witnessed_by/at/deployment, and sets signed_off:true. release-witness-gate.mjs enforces that every
// user-visible entry is witnessed and every backend entry names evidence (full-coverage gate).
//
// The batch is bounded by the last release that ACTUALLY SHIPPED — not the last tag that exists.
// A tag is not a release: a candidate can be tagged, published, fail its witness, and be abandoned
// (v0.12.5 was). Keying the baseline off tag existence lets an abandoned candidate's whole batch
// fall through a hole — v0.12.4's receipt ends before it, v0.12.6's begins after it — so those PRs
// reach users in the next promote with no entry in any manifest. `shared/docs/releases/<tag>/witness.json` is
// the record of a release (shared/docs/releases/README.md: "the receipt is the record"), so the baseline is the
// greatest lower tag that HAS one. An abandoned tag has no receipt and can never become a baseline.
//
// Usage: RELEASE_VERSION=vX.Y.Z GITHUB_REPOSITORY=owner/repo node shared/checks/release/release-witness-script.mjs
//        [> shared/docs/releases/vX.Y.Z/witness.json]   (writes to stdout)
//        RELEASE_PREV_TAG=vA.B.C  — override the baseline explicitly (escape hatch; logged loudly)

import { execSync } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Compared by real path, so a run through a symlinked checkout still runs the script.
const IS_MAIN = Boolean(process.argv[1]) && realpathSync(fileURLToPath(import.meta.url)) === realpathSync(process.argv[1]);

// A release compare carries every file patch, so the payload scales with the batch, not with
// what these scripts read from it. v0.12.18...v0.12.22 returned 1.51 MB and blew execSync's 1 MB
// default, taking the gate out on exactly the largest releases. Bound it well above any batch.
const MAX_GH_BYTES = 256 * 1024 * 1024;

const REPO = process.env.GITHUB_REPOSITORY;
const VERSION = process.env.RELEASE_VERSION;
if (IS_MAIN && (!REPO || !VERSION)) { console.error("release-witness-script: RELEASE_VERSION + GITHUB_REPOSITORY required"); process.exit(2); }

const ROOT = execSync("git rev-parse --show-toplevel", { encoding: "utf8" }).trim();
const hasReceipt = (tag) => existsSync(`${ROOT}/shared/docs/releases/${tag}/witness.json`);

function ghRaw(p) { let e; for (let i = 0; i < 3; i++) { try { return execSync(`gh api "${p}"`, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], maxBuffer: MAX_GH_BYTES }); } catch (x) { e = x; } } throw e; }
const ghj = (p) => JSON.parse(ghRaw(p));

function parseVer(t) { const m = String(t).match(/^v?(\d+)\.(\d+)\.(\d+)(?:-(.+))?$/); return m ? { core: [+m[1], +m[2], +m[3]], pre: m[4] || null, raw: t } : null; }
function cmpVer(a, b) { for (let i = 0; i < 3; i++) if (a.core[i] !== b.core[i]) return a.core[i] - b.core[i]; if (a.pre === b.pre) return 0; if (!a.pre) return 1; if (!b.pre) return -1; return a.pre < b.pre ? -1 : 1; }
function prevTag() {
  if (process.env.RELEASE_PREV_TAG) {
    console.error(`release-witness-script: baseline OVERRIDDEN by RELEASE_PREV_TAG=${process.env.RELEASE_PREV_TAG}`);
    return process.env.RELEASE_PREV_TAG;
  }
  const cur = parseVer(VERSION), tags = [];
  for (let pg = 1; pg <= 10; pg++) { const b = ghj(`repos/${REPO}/tags?per_page=100&page=${pg}`); for (const t of b) { const p = parseVer(t.name); if (p && !p.pre) tags.push(p); } if (b.length < 100) break; }
  const lower = tags.filter((t) => cmpVer(t, cur) < 0).sort(cmpVer);
  if (!lower.length) return null;
  // Walk down from the nearest tag to the last one that SHIPPED (carries a receipt). Skipped tags
  // are abandoned candidates: their PRs never reached users, so they belong in THIS batch — the
  // batch is what the promote actually hands users, which is (last shipped) → (this version).
  for (let i = lower.length - 1; i >= 0; i--) {
    if (hasReceipt(lower[i].raw)) {
      const skipped = lower.slice(i + 1).map((t) => t.raw);
      if (skipped.length) console.error(`release-witness-script: baseline ${lower[i].raw} (last SHIPPED) — skipping abandoned candidate(s) ${skipped.join(", ")}: tagged but no shared/docs/releases/<tag>/witness.json, so their PRs ship with ${VERSION} and are batched here`);
      return lower[i].raw;
    }
  }
  // Bootstrap: no receipts exist yet (pre-ADR-0029 history). Fall back to the nearest tag.
  console.error(`release-witness-script: no prior receipt under ${VERSION}; falling back to nearest tag ${lower[lower.length - 1].raw}`);
  return lower[lower.length - 1].raw;
}
function batchPRs(prev) {
  const nums = new Set();
  for (let pg = 1; pg <= 30; pg++) { const c = ghj(`repos/${REPO}/compare/${prev}...${VERSION}?per_page=100&page=${pg}`); const cs = c.commits || []; for (const x of cs) { const m = (x.commit?.message || "").split("\n")[0].match(/\(#(\d+)\)\s*$/); if (m) nums.add(+m[1]); } if (cs.length < 100) break; }
  return [...nums].sort((a, b) => a - b);
}

// Classify a PR from the files it changed. Returns {visibility, platform, evidence[]}.
const PLATFORM = [
  [/modules\/join\/src\/msteams\//, "ms-teams"], [/modules\/join\/src\/jitsi\//, "jitsi"],
  [/modules\/join\/src\/googlemeet\//, "google-meet"], [/modules\/join\/src\/zoom\//, "zoom"],
];
export function classify(files) {
  const paths = files.map((f) => f.filename);
  const evidence = paths.filter((p) => /(^|\/)(test_[^/]+\.py|[^/]+\.test\.ts)$|(^|\/)tests?\//.test(p));
  // gate/seal signals count as named evidence too (a gate IS the standing proof).
  for (const p of paths) {
    if (/shared\/checks\/gates\.mjs$/.test(p)) evidence.push("shared/checks/gates.mjs (gate)");
    if (/\.seal\.json$/.test(p)) evidence.push(`${p} (seal gate)`);
    if (/meetings\/shared\/deploy\/db-budget\.json$/.test(p)) evidence.push("gate:db-budget");
    if (/\.github\/workflows\/[^/]+\.yml$/.test(p)) evidence.push(`${p} (CI leg)`);
  }
  const isTest = (p) => /(test_|\.test\.|\/tests?\/(?!conformance\/(?!.*\/?tests\/)))/.test(p);
  const nonTest = paths.filter((p) => !isTest(p));

  let platform = null;
  for (const [re, name] of PLATFORM) if (paths.some((p) => re.test(p))) { platform = name; break; }

  // user-visible signals
  const botBehavior = nonTest.some((p) => /^meetings\/bot\/|^meetings\/clients\/(dashboard|extension|transcript-rendering)\/|^meetings\/desktop\//.test(p));
  const recordings = nonTest.some((p) => /recordings\//.test(p));
  const docs = nonTest.some((p) => /^shared\/docs\//.test(p));
  // ci-governance: touches ONLY tooling/gates/workflows/seals (no runtime source)
  const onlyCi = nonTest.length > 0 && nonTest.every((p) => /^shared\/checks\/|^\.github\/|\.seal\.json$|\/checks\/seals\/|^package\.json$|^meetings\/shared\/deploy\/db-budget\.json$/.test(p));
  // config-contract / boot preflight is operator-visible (fail-closed on missing config)
  const bootConfig = nonTest.some((p) => /config_preflight\.py$|config\.v1\.json$/.test(p));

  let visibility;
  if (botBehavior || recordings) visibility = "user-visible";
  else if (bootConfig) visibility = "user-visible";        // operator observes the fail-closed boot
  else if (onlyCi) visibility = "ci-governance";
  else if (docs && nonTest.every((p) => /^shared\/docs\//.test(p))) visibility = "docs";
  else visibility = "backend";

  return { visibility, platform, evidence: [...new Set(evidence)] };
}

if (IS_MAIN) main();

function main() {
const prev = prevTag();
if (!prev) { console.error(`::error ::no prior release tag < ${VERSION}; cannot bound the batch`); process.exit(1); }
const prs = batchPRs(prev);
if (!prs.length) { console.error(`::error ::empty batch ${prev}...${VERSION}`); process.exit(1); }

const values = [];
for (const num of prs) {
  const pr = ghj(`repos/${REPO}/pulls/${num}`);
  const title = (pr.title || "").trim();
  if (/^release: .*version bump/i.test(title)) continue;   // release mechanics, not a value
  let files = []; for (let pg = 1; pg <= 10; pg++) { const f = ghj(`repos/${REPO}/pulls/${num}/files?per_page=100&page=${pg}`); files.push(...f); if (f.length < 100) break; }
  const c = classify(files);
  const entry = { pr: String(num), title, visibility: c.visibility };
  if (c.platform) entry.platform = c.platform;
  if (c.visibility === "user-visible") {
    entry.witness_step = `LIVE — witness the delivered value: ${title}. (Fill the exact action + what you observe.)`;
    entry.pass = "";               // the witness fills the pass criterion actually observed
    entry.witnessed = false;
    entry.observation = "";
  } else {
    entry.witnessed = "by-proxy";
    entry.evidence = c.evidence.length ? c.evidence.join(", ") : "NAME THE PROOF (test / validate leg / gate) — none auto-detected";
  }
  values.push(entry);
}

const receipt = {
  version: VERSION,
  candidate: VERSION,
  generated_from: `${prev}...${VERSION}`,
  witnessed_by: "",
  witnessed_at: "",
  // Digest shape is enforced by the gate: FULL 64-hex sha256 values, no prefixes/ellipses — the
  // deployment field pins WHICH BYTES were witnessed (#713). The hint below ships in the emitted
  // skeleton so the operator is asked for the full values at fill time.
  deployment: "<compose|lite|helm> (…, image index sha256:<64-hex> (linux/<arch> image sha256:<64-hex>))",
  // D-L4: the witness walks a DELIVERED deployment — the agent provisions, pre-validates,
  // and records it here. The gate refuses a receipt without it.
  witness_deployment: { url: "", provisioned_by: "", prevalidated: [] },
  values,
  signed_off: false,
};
console.error(`release-witness-script — ${values.length} value(s) from ${prev}...${VERSION}: ` +
  `${values.filter((v) => v.witnessed === false).length} user-visible (walk live), ` +
  `${values.filter((v) => v.witnessed === "by-proxy").length} by-proxy.`);
console.log(JSON.stringify(receipt, null, 2));
}
