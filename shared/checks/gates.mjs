#!/usr/bin/env node
/**
 * The vexa 0.12 gate suite (ARCHITECTURE.md §4). Each gate is GREEN-ON-EMPTY and becomes
 * real as content lands — "an artifact exists only when gate-green" (P9).
 * Usage: node shared/checks/gates.mjs [readme|isolation|isolation-py|exports|graph|graph-py|schema|
 *                                contract-version|config-contract|python|stack|node|health|access|
 *                                tracing|replay|telemetry|eval|licenses|compose|execution-env|
 *                                lite-makefile|product-version|domain-doors|image-sources|fact-parity|vendor-payload|host-demands|brain-meetings|capabilities|calm|
 *                                bank-profile|brain-packages|brain-install|brain-sealed|fast|all]
 */
import { readdirSync, existsSync, lstatSync, readFileSync, writeFileSync, statSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { execSync, execFileSync, spawn, spawnSync } from "node:child_process";
// execFileSync, not execSync, wherever a command carries a PATH we computed (ROOT is
// process.cwd(), so every such path is an environment value): an argv array is handed to
// execve directly, so there is no shell to reinterpret a space, a quote or a `;` in the
// checkout path (CodeQL js/shell-command-injection-from-environment). The remaining execSync
// calls are either constant command strings or genuine shell pipelines (grep … | grep -v …
// || true), which need a shell by construction.
import { createHash } from "node:crypto";
import { checkDomainDoors, ALLOW_PATH as DOORS_ALLOW } from "./tree/domain-doors.mjs";
import { packagesOf, sourceOf, whereIs } from "./tree/service-layouts.mjs";
import { checkParity, MANIFEST_PATH as PARITY_MANIFEST } from "./tree/parity.mjs";
import { checkVendorPayload, NATIVE_DIR } from "./tree/vendor-payload.mjs";
import { checkHostDemands, LEDGER_PATH as HOST_DEMANDS_LEDGER, TABLE_DOC as HOST_DEMANDS_TABLE } from "./tree/host-demands.mjs";
import { checkBrainMeetings } from "./across-systems/brain-meetings.mjs";
import { checkCapabilities, REGISTER_PATH as CAPABILITIES } from "./tree/capabilities.mjs";
import { checkPythonLicenses, INDEX_FILE as PY_LICENSE_INDEX } from "./release/python-licenses.mjs";
import { collectPinnedImages, trackedFiles, isDockerfile } from "./release/pinned-images.mjs";
import { npmLockInventory } from "./release/npm-locks.mjs";
import { checkImageSources, describe as describeImageSource } from "./release/image-sources.mjs";
import { checkVersions } from "./release/version.mjs";
import { checkProductVersion, ALLOW_PATH as VERSION_ALLOW } from "./release/product-version.mjs";
import { MINT_VERSION, judgeMintOutput, judgeRepoLinks } from "./tree/docs-links.mjs";
import { DEPCRUISE_CONFIG, sourceFiles, suspects, TARGETS } from "./tree/import-graph.mjs";
import { checkCalmControls, runCalmCli, CALM_CLI_VERSION } from "./tree/calm.mjs";

const ROOT = process.cwd();
const HERE = dirname(fileURLToPath(import.meta.url));
const SKIP = new Set(["node_modules", "dist", ".turbo", "__pycache__", "test-results", "playwright-report", "coverage"]);
const skippable = (name) => name.startsWith(".") || SKIP.has(name) || name.endsWith(".egg-info");
const rel = (p) => p.slice(ROOT.length + 1) || ".";
// Every gate's errors print through here, so the missing-dependency hint lives here too: it is
// appended AFTER each caller's .slice(), so the one line that tells the operator what to actually
// do can never be the part that gets truncated, and no individual gate has to remember to say it.
// A fresh worktree has no node_modules, and a gate failing for that reason reads like a code
// defect until something names the real fix (Vexa-ai/vexa#1107).
const DEPS_MISSING = /ERR_MODULE_NOT_FOUND|Cannot find (?:module|package)/;
const fail = (msgs) => {
  for (const m of msgs) console.error("  ✗ " + m);
  if (msgs.some((m) => DEPS_MISSING.test(String(m))))
    console.error("  → hint: did you run `pnpm install` in this worktree? A fresh worktree has no node_modules.");
  return false;
};

// Text of a failed execSync, for the operator who has to act on it.
//
// The obvious `errText(e)` is wrong, and wrong in the worst
// possible direction: with `stdio: "pipe"` a child that writes only to stderr leaves
// `e.stdout` as a ZERO-LENGTH Buffer, and an empty Buffer is an object, so it is TRUTHY.
// The `||` chain short-circuits on it and the real diagnostic is discarded — the gate prints
// its own name, a colon, and nothing. Measured on 2026-08-10: every gate:schema failure had
// been silent since the gate was written, and the only move left to the operator is
// `--no-verify`, which is precisely the habit these hooks exist to prevent
// (Vexa-ai/vexa#1107).
//
// Prefer stdout, fall back to stderr, then to the error itself — choosing on LENGTH, never
// on truthiness.
const errText = (e) => {
  const out = e?.stdout?.length ? e.stdout : (e?.stderr?.length ? e.stderr : e);
  return (out ?? "").toString();
};

// Runs many small check scripts in one node process (shared/checks/batch-checks.mjs) → [{ code, out }] in order.
function runChecks(jobs) {
  if (!jobs.length) return [];
  const r = spawnSync("node", [join(ROOT, "shared", "checks", "batch-checks.mjs")], { cwd: ROOT, input: JSON.stringify(jobs), encoding: "utf8", maxBuffer: 64 << 20 });
  let results; try { results = JSON.parse(r.stdout); } catch { results = null; }
  // No answer for every script means nothing was proven: each one failed.
  if (r.status !== 0 || !Array.isArray(results) || results.length !== jobs.length)
    return jobs.map(() => ({ code: 1, out: `the check runner died (exit ${r.status}): ${(r.stderr || r.stdout || String(r.error || "")).slice(0, 600)}` }));
  return results;
}

// Directories git ignores are build output, not the tree (the dashboard build writes
// meetings/clients/dashboard/public/ files on every run): no per-directory gate walks them, so a gate
// reads the same in a fresh checkout and after a build. Outside a git checkout nothing is ignored.
let ignoredDirs;
function gitIgnoredDirs() {
  if (!ignoredDirs) {
    try {
      const out = execFileSync("git", ["ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z"],
        { cwd: ROOT, stdio: ["ignore", "pipe", "ignore"], maxBuffer: 64 << 20 }).toString();
      ignoredDirs = new Set(out.split("\0").filter((p) => p.endsWith("/")).map((p) => join(ROOT, p.slice(0, -1))));
    } catch { ignoredDirs = new Set(); }
  }
  return ignoredDirs;
}

function walkDirs(dir = ROOT, acc = []) {
  for (const name of readdirSync(dir)) {
    if (skippable(name)) continue;
    const p = join(dir, name);
    if (gitIgnoredDirs().has(p)) continue;
    let s; try { s = statSync(p); } catch { continue; }
    if (s.isDirectory()) {
      if (existsSync(join(p, ".gateignore"))) continue;   // a folder whose .gateignore says why it is out of the per-folder gates
      acc.push(p); walkDirs(p, acc);
    }
  }
  return acc;
}
const packageDirs = () => walkDirs().filter((d) => existsSync(join(d, "package.json")));

// recursive: does any non-ignored file under `dir` match `re`? (used by the named eval gates
// to discover harnesses by filename without hard-coding full paths)
function findFile(dir, re) {
  if (!existsSync(dir)) return false;
  for (const name of readdirSync(dir)) {
    if (skippable(name)) continue;
    const p = join(dir, name);
    let s; try { s = statSync(p); } catch { continue; }
    if (s.isDirectory()) { if (findFile(p, re)) return true; }
    else if (re.test(name)) return true;
  }
  return false;
}
// a Python service that stands up a FastAPI app (→ must answer gate:health). A package
// that builds no app is exempt.
const hasFastApiApp = (d) => sourceOf(rel(d), ROOT).some((src) => findFile(join(ROOT, src), /\.py$/) &&
  (() => { try { execFileSync("grep", ["-rql", "FastAPI(", join(ROOT, src)], { stdio: "pipe" }); return true; } catch { return false; } })());
// A project's test files whose name matches `re`, wherever they stand in it: in tests/, beside the code they
// test, or in its root. A folder with a pyproject.toml of its own is another project and is left out.
function testsOf(project, re, dir = project) {
  return readdirSync(dir, { withFileTypes: true }).filter((e) => !skippable(e.name)).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return existsSync(join(p, "pyproject.toml")) ? [] : testsOf(project, re, p);
    return re.test(e.name) ? [p.slice(project.length + 1)] : [];
  }).sort();
}
const pytest = (project, files) => execFileSync("uv", ["run", "pytest", "-q", ...files], { cwd: project, stdio: "pipe" });
const pyPackages = () => walkDirs().filter((d) => existsSync(join(d, "pyproject.toml")) &&
  (existsSync(join(d, "tests")) || testsOf(d, /^test_.*\.py$/).length));

// a published contract is a `<domain>/contracts/X.vN` dir carrying JSON Schema file(s)
const contractVersionDirs = () => walkDirs().filter(
  (d) => /(^|\/)contracts\/[^/]+\.v\d+$/.test(rel(d).replace(/\\/g, "/")) &&
         readdirSync(d).some((f) => f.endsWith(".schema.json"))
);
// the seal hash of a contract = sha256 over its (name-sorted) *.schema.json bytes AND its rule
// sources: the top-level *.py beside the schema is the contract's canonical executable rule, vendored
// verbatim into every consumer (outbound-url.v1/ssrf.py, meeting-bundle.v1/bundle_codec.py, …). A
// semantic change there — a new allowance, a widened range — is a contract change exactly like a
// schema edit, so it moves the seal and goes through contract review.
const sealedContractFile = (f) => f.endsWith(".schema.json") || f.endsWith(".py");
function schemaHash(d) {
  const h = createHash("sha256");
  for (const f of readdirSync(d).filter(sealedContractFile).sort())
    h.update(f + "\0").update(readFileSync(join(d, f)));
  return h.digest("hex");
}

// gate:readme (P12) — every top folder and every module has a README.md that says why it exists. A folder
// inside a module (the nearest folder above it with a package.json or a pyproject.toml) needs none of its own
// where the module's README names it, as `name/`, alone or in a path.
function gateReadme() {
  const text = (d) => { const r = join(d, "README.md"); return existsSync(r) ? readFileSync(r, "utf8").trim() : ""; };
  const isModule = (d) => existsSync(join(d, "package.json")) || existsSync(join(d, "pyproject.toml"));
  const named = (d) => {
    if (d === ROOT || isModule(d)) return false;
    let up = dirname(d);
    while (up !== ROOT && !isModule(up)) up = dirname(up);
    return up !== ROOT && text(up).split(/[^\w.\-/]+/).some((word) => word.split("/").slice(0, -1).includes(basename(d)));
  };
  // A folder named tests, and what lies under it, says what it is by its name.
  const dirs = [ROOT, ...walkDirs()].filter((d) => !rel(d).split("/").includes("tests"));
  const missing = dirs.filter((d) => !text(d) && !named(d));
  if (missing.length) return fail(missing.map((d) => `missing/empty README: ${rel(d)}/ (inside a module, its README may name the folder instead)`));
  console.log(`  ✓ gate:readme — ${dirs.length} dirs: each has a README, or its module's README names it`);
  return true;
}

// gate:docs-version (D6c) — the docs DECLARE which release they reflect, and it must equal the
// released control-plane. The `docs-reflects:` marker in shared/docs/docs/changelog.mdx is asserted equal
// to Chart.yaml appVersion, so a release version-bump that forgets to advance the docs stamp reds
// CI — the docs cannot silently lag the release.
function gateDocsVersion() {
  const chart = join(ROOT, "meetings", "shared", "deploy", "helm", "charts", "vexa", "Chart.yaml");
  const changelog = join(ROOT, "shared", "docs", "docs", "changelog.mdx");
  if (!existsSync(chart)) return fail(["gate:docs-version — Chart.yaml not found"]);
  if (!existsSync(changelog)) return fail(["gate:docs-version — shared/docs/docs/changelog.mdx not found"]);
  const appV = (readFileSync(chart, "utf8").match(/^appVersion:\s*"?([^"\s]+)"?/m) || [])[1];
  const docsV = (readFileSync(changelog, "utf8").match(/docs-reflects:\s*([0-9A-Za-z.\-]+)/) || [])[1];
  if (!appV) return fail(["gate:docs-version — could not read appVersion from Chart.yaml"]);
  if (!docsV) return fail(["gate:docs-version — no `docs-reflects: <version>` marker in shared/docs/docs/changelog.mdx"]);
  if (docsV !== appV) return fail([
    `gate:docs-version — docs reflect ${docsV} but the released appVersion is ${appV}.`,
    "   Update the `docs-reflects:` marker (+ the visible line) in shared/docs/docs/changelog.mdx to match,",
    "   as part of the release version-bump — the docs must not lag the release.",
  ]);
  // The version has one source (the VERSION file); every surface that names it must agree (shared/checks/release/version.mjs).
  const bad = checkVersions(ROOT);
  if (bad.length) return fail([
    "gate:docs-version — a surface names a different version than VERSION:",
    ...bad.map((b) => `   ${b.file}: ${b.found} (VERSION says ${b.want})`),
    "   Run `node shared/checks/release/version.mjs set <version>` to write one version everywhere.",
  ]);
  console.log(`  ✓ gate:docs-version — docs reflect v${docsV}; VERSION and every surface derived from it agree`);
  return true;
}

// gate:product-version (P23 — one writer per fact) — the product's version is written in VERSION, and
// elsewhere only on the surfaces shared/checks/release/version.mjs writes at a release. A version declared anywhere
// else (a manifest, a chart, a `version=` in code, a Vexa image tag, a title with a number) fails
// unless the allow list names the place and why. The rule lives in shared/checks/release/product-version.mjs.
function gateProductVersion() {
  let res;
  try { res = checkProductVersion(ROOT); }
  catch (e) { return fail([`product-version: the checker or ${VERSION_ALLOW} itself failed — ${errText(e).slice(0, 800)}`]); }
  if (res.errs.length) return fail(["product-version (P23, one writer per fact) — the version is written outside VERSION and its surfaces:", ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:product-version — ${res.version} on ${res.surfaces} surfaces · ${res.files} file(s) scanned, none declares it elsewhere · ${res.allowed} place(s) with a version of their own, each with its reason in ${VERSION_ALLOW}`);
  return true;
}

// gate:exports (P6) — every LIBRARY package locks its front door with "exports".
// "private": true packages are not published libraries (CLI tools, harnesses, apps) → exempt.
function gateExports() {
  const libs = packageDirs().filter((d) => {
    try { return !JSON.parse(readFileSync(join(d, "package.json"), "utf8")).private; }
    catch { return true; }   // unreadable → still check it (will be flagged below)
  });
  const bad = libs.filter((d) => {
    try { return !JSON.parse(readFileSync(join(d, "package.json"), "utf8")).exports; }
    catch { return true; }
  });
  if (bad.length) return fail(bad.map((d) => `library package without "exports": ${rel(d)}`));
  console.log(`  ✓ gate:exports — ${libs.length} library package(s) lock their front door`);
  return true;
}

// gate:isolation (P2) — run every brick's own check-isolation. A package without one is a brick nobody
// checks, and nothing would say so, so every package carries one, bar the reasoned exemptions below.
const ISOLATION_EXEMPT = {
  "meetings/bot/mock/install": "the list and lock of what the mock bot image installs: it holds no source",
  "meetings/shared/checks/eval": "the L4 eval harness: run by hand against a live deployment, outside the pnpm workspace, and it declares no dependencies, so there is no declared boundary for a check to hold",
};
function gateIsolation() {
  const missing = packageDirs().filter((d) => !existsSync(join(d, "scripts", "check-isolation.js")) && !ISOLATION_EXEMPT[rel(d)]);
  if (missing.length) return fail(missing.map((d) => `package with no scripts/check-isolation.js: ${rel(d)}`));
  const found = walkDirs()
    .map((d) => [d, join(d, "scripts", "check-isolation.js")])
    .filter(([, s]) => existsSync(s));
  const results = runChecks(found.map(([, s]) => ({ script: s })));
  for (const [i, [d]] of found.entries())
    if (results[i].code !== 0) return fail([`isolation failed in ${rel(d)}: ${results[i].out.slice(0, 300)}`]);
  console.log(`  ✓ gate:isolation — ${found.length} brick(s) checked`);
  return true;
}

// gate:graph (P3) — acyclic + allowed-edges via dependency-cruiser, once packages exist
function gateGraph() {
  if (!packageDirs().length) { console.log("  ✓ gate:graph — no packages yet (green-on-empty)"); return true; }
  const targets = TARGETS.filter((d) => existsSync(join(ROOT, d)));
  // dependency-cruiser decides, run from this checkout's own packages: `npx depcruise` without them
  // fetched an unrelated placeholder that exits 0 and checked nothing. `fast` first reads the imports
  // as text and stops there when that finds nothing.
  const quick = process.env.GATE_GRAPH_QUICK ? suspects(ROOT) : { files: 1, found: [] };
  if (!quick.files) return fail(["gate:graph — no source file was read"]);
  if (!process.env.GATE_GRAPH_QUICK || quick.found.length) {
    const bin = join(ROOT, "node_modules", ".bin", "depcruise");
    if (!existsSync(bin)) return fail(["gate:graph — dependency-cruiser is not installed here (run `pnpm install`)" + (quick.found.length ? ", and the quick reading found:" : ""), ...quick.found.slice(0, 10)]);
    try { execFileSync(bin, ["--config", DEPCRUISE_CONFIG, "--no-progress", ...targets], { stdio: "pipe" }); }
    catch (e) { return fail([`dependency-cruiser:\n${errText(e)}`]); }
  }
  console.log("  ✓ gate:graph — acyclic + allowed-edges");
  return true;
}

// gate:isolation-py (P2, Python twin) — the Python modular-monolith boundary check. Mirrors the TS
// bricks' check-isolation.js: scans every Python package's src/**\/*.py imports; a sibling-package
// import is allowed ONLY if it is the package's own module, a declared pyproject dependency, or an
// entry in shared/checks/tree/isolation-py.mjs's ALLOWED_EDGES table (the legit test→prod + shared-models
// edges). A forbidden cross-package import → RED, with the file path. Green-on-empty.
function gateIsolationPy() {
  const s = join(ROOT, "shared", "checks", "tree", "isolation-py.mjs");
  try { execFileSync("node", [s, "--mode=isolation"], { stdio: "pipe" }); }
  catch (e) { return fail([`python isolation:\n${errText(e).slice(0, 1200)}`]); }
  console.log("  ✓ gate:isolation-py — every Python sibling import is own-module, declared, or an allowed edge");
  return true;
}

// gate:graph-py (P3, Python twin) — the Python allowed-edges DAG (the .dependency-cruiser.cjs intent
// for Python). Encodes: acyclic; vexa_runtime imports nothing above; every real src→src
// cross-package edge is an allow-listed entry; conformance → {vexa_gateway, vexa_meeting_api} only
// (P2 folded the collector into vexa_meeting_api). A cycle or an unlisted edge → RED. Shares the one scan
// with isolation-py (DRY). Green-on-empty.
function gateGraphPy() {
  const s = join(ROOT, "shared", "checks", "tree", "isolation-py.mjs");
  try { execFileSync("node", [s, "--mode=graph"], { stdio: "pipe" }); }
  catch (e) { return fail([`python graph:\n${errText(e).slice(0, 1200)}`]); }
  console.log("  ✓ gate:graph-py — Python cross-package edges acyclic + allow-listed");
  return true;
}

// gate:test-isolation (P2/P9) — the TEST lane obeys the SAME module boundary as prod: a test must not
// reach around a contract into a sibling package's internals. TS test files (`*.test.ts`) already live
// under each brick's src/ and so are covered by gate:isolation; this closes the Python gap by scanning
// every Python package's tests/ with the same allowed-edges rule (isolation-py.mjs --mode=test-isolation).
// Green-on-empty.
function gateTestIsolation() {
  const s = join(ROOT, "shared", "checks", "tree", "isolation-py.mjs");
  try { execFileSync("node", [s, "--mode=test-isolation"], { stdio: "pipe" }); }
  catch (e) { return fail([`python test-isolation:\n${errText(e).slice(0, 1200)}`]); }
  console.log("  ✓ gate:test-isolation — no Python test imports a sibling module's internals (test lane gated, P2)");
  return true;
}

// gate:arch-report (P9) — the architecture-compliance map is GREEN: every modularity principle
// (P2·P3·P4·P6·P12·P23) resolves to a passing gate. shared/checks/tree/arch-report.mjs --check re-runs each and
// fails loud if any is red, AND fails when shared/docs/docs/governance/arch-compliance.mdx differs from what
// the tree renders now — so "fully modular" is a claim backed by mechanical evidence, and the map
// says what is true today. Green-on-empty before the report generator lands.
function gateArchReport() {
  const s = join(ROOT, "shared", "checks", "tree", "arch-report.mjs");
  if (!existsSync(s)) { console.log("  ✓ gate:arch-report — no report generator yet (green-on-empty)"); return true; }
  try { execFileSync("node", [s, "--check"], { stdio: "pipe" }); }
  catch (e) { return fail([`arch-report:\n${errText(e).slice(0, 900)}`]); }
  console.log("  ✓ gate:arch-report — every modularity principle maps to a green gate, and the committed map is current (P9)");
  return true;
}

// gate:capabilities (P9) — what Vexa can do is a checked list: every row of shared/docs/capabilities.json names
// code that exists and a setting the code reads, and the docs page and README table are what the list writes.
// Never green on an empty list. Rows with no test or no guide pass and are counted here.
function gateCapabilities() {
  let res;
  try { res = checkCapabilities(ROOT); }
  catch (e) { return fail([`capabilities: the checker itself failed — ${errText(e).slice(0, 800)}`]); }
  if (res.errs.length) return fail([`capabilities — ${CAPABILITIES} does not hold:`, ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:capabilities — ${res.rows} abilities, each with its code and setting found; page and README table fresh. ${res.noTest.length} have no test, ${res.noDocs.length} no guide (listed by node shared/checks/tree/capabilities.mjs)`);
  return true;
}

// gate:schema (P4/P8) — schemas/*.v1 goldens conform on both languages
function gateSchema() {
  const contracts = walkDirs().filter(
    (d) => /(^|\/)contracts\/[^/]+\.v\d+$/.test(rel(d).replace(/\\/g, "/")) && existsSync(join(d, "validate.mjs"))
  );
  if (!contracts.length) { console.log("  ✓ gate:schema — no contracts yet (green-on-empty)"); return true; }
  // `fast` runs this gate as several processes, each with its share of the contracts.
  const [part, parts] = (process.env.GATE_SHARE || "0/1").split("/").map(Number);
  if (!(parts >= 1 && part >= 0 && part < parts)) return fail([`gate:schema — GATE_SHARE must be i/n, got ${process.env.GATE_SHARE}`]);
  const all = contracts.length;
  contracts.splice(0, all, ...contracts.filter((_, i) => i % parts === part));
  const results = runChecks(contracts.map((d) => ({ script: join(d, "validate.mjs"), args: ["--check"] })));
  for (const [i, d] of contracts.entries())
    if (results[i].code !== 0) return fail([`schema ${rel(d)}:\n${results[i].out}`]);
  console.log(`  ✓ gate:schema — ${contracts.length} contract(s) conform (goldens ≡ schema)`);
  return true;
}

// gate:contract-version (P4) — a published `.vN` is FROZEN once sealed. `meetings/shared/checks/seals/contracts.json` pins
// each sealed contract's schema and rule source by hash; this gate fails if either changed. The fix routes
// through a human: a BREAKING change adds the next version dir (X.v2, leaving X.v1 intact); a
// BACK-COMPATIBLE change re-seals (`pnpm seal:contracts`) — a one-line seal diff that rides a
// contract review. Unsealed contracts (still in development) are reported, not failed.
const SEAL_FILE = join(ROOT, "meetings/shared/checks/seals/contracts.json");
const ARCH_FILE = join(ROOT, "shared/docs/calm/architecture.calm.json");
const ARCH_SEAL = join(ROOT, "shared/docs/calm/architecture.seal.json");
const SCHEMA_SEAL = join(ROOT, "meetings/shared/checks/seals/schema.json");  // #db-seal — frozen DB schema (tables+columns)
// canonical hash of the chart (parsed → re-stringified, so formatting/whitespace doesn't churn the seal)
const archHash = () => createHash("sha256").update(JSON.stringify(JSON.parse(readFileSync(ARCH_FILE, "utf8")))).digest("hex");
function gateContractVersion() {
  const dirs = contractVersionDirs();
  if (!dirs.length) { console.log("  ✓ gate:contract-version — no contracts yet (green-on-empty)"); return true; }
  const seal = existsSync(SEAL_FILE) ? JSON.parse(readFileSync(SEAL_FILE, "utf8")) : {};
  const changed = [], unsealed = [];
  for (const d of dirs) {
    const key = rel(d).replace(/\\/g, "/");
    if (!(key in seal)) { unsealed.push(key); continue; }
    if (seal[key] !== schemaHash(d)) changed.push(key);
  }
  if (changed.length) return fail(changed.map((k) =>
    `sealed contract changed: ${k} — a published .vN is frozen. BREAKING change → add the next version (vN+1); ` +
    `BACK-COMPATIBLE change → re-seal with \`pnpm seal:contracts\` in its own pull request, read by a person.`));
  // A SEAL ENTRY WITH NO CONTRACT BEHIND IT. The loop above walks the DIRS, so an entry for a
  // deleted contract is never read and never fails — `processed-notes.v1` stayed sealed long after
  // the pipeline that produced it was removed. A stale pin is not harmless: it is the
  // seal file asserting that something is frozen when nothing is.
  const sealedDirs = new Set(dirs.map((d) => rel(d).replace(/\\/g, "/")));
  const orphaned = Object.keys(seal).filter((k) => !sealedDirs.has(k));
  if (orphaned.length) return fail(orphaned.map((k) =>
    `sealed contract no longer exists: ${k} — remove it from meetings/shared/checks/seals/contracts.json (or restore the ` +
    `contract). A pin with nothing behind it freezes nothing.`));
  const note = unsealed.length ? `; ${unsealed.length} unsealed (in development): ${unsealed.join(", ")}` : "";
  console.log(`  ✓ gate:contract-version — ${dirs.length - unsealed.length} sealed contract(s) frozen${note}`);
  return true;
}

// A skipped test is green without having run, so the skips are counted aloud, with pytest's own reasons.
function pytestSkips(out) {
  const reasons = new Map();
  for (const [, n, reason] of out.matchAll(/^SKIPPED \[(\d+)\] (?:\S+?:(?:\d+:)? )?(.*)$/gm)) reasons.set(reason, (reasons.get(reason) || 0) + Number(n));
  return { count: [...reasons.values()].reduce((a, b) => a + b, 0), reasons };
}

// gate:python — pytest in every Python package (a dir with pyproject.toml + tests/)
//
// `catch (e) { return fail(...) }` used to sit INSIDE this loop, so the first red package
// returned immediately and every later package was never even invoked — not run, not skipped,
// just silently absent from the log. The gate under-reported by construction: this is the
// mechanism behind #1434's "CI never executed lite or the rig". Collect every package's result, run the WHOLE population every time, then fail once naming every red package — so one
// `pnpm gate:python` run shows the real blast radius instead of red → fix → push → discover the
// next one.
function gatePython() {
  const pkgs = walkDirs().filter((d) => existsSync(join(d, "pyproject.toml")) && existsSync(join(d, "tests")));
  if (!pkgs.length) { console.log("  ✓ gate:python — no Python packages yet (green-on-empty)"); return true; }
  const failures = [];
  let skipped = 0;
  for (const d of pkgs) {
    // A service's `production` group holds its database and storage clients. Without it the tests that import
    // them stop at collection, or skip and are never run here.
    const group = /^production = /m.test(readFileSync(join(d, "pyproject.toml"), "utf8")) ? "--group production " : "";
    try {
      const skips = pytestSkips(execSync(`uv run ${group}pytest -q -rs`, { cwd: d, stdio: "pipe", maxBuffer: 64 * 1024 * 1024 }).toString());
      if (skips.count) console.log([`  ⚠ ${rel(d)}: ${skips.count} test(s) skipped`, ...[...skips.reasons].map(([why, n]) => `      ${n} × ${why}`)].join("\n"));
      skipped += skips.count;
    }
    catch (e) { failures.push(`pytest ${rel(d)}:\n${errText(e)}`); }
  }
  if (failures.length) return fail([`${failures.length}/${pkgs.length} package(s) failed pytest:`, ...failures]);
  console.log(`  ✓ gate:python — ${pkgs.length} package(s) · pytest green${skipped ? `, ${skipped} test(s) skipped` : ""}`);
  return true;
}

// gate:stack — the backing-stack evals (postgres·redis·admin-api). A stack-eval package
// is a Python package (pyproject + tests/) whose tests/ carries a `test_stack_*.py`. Runs them via
// `uv run pytest`. AUTONOMOUS: the evals use testcontainers (ephemeral docker PG+Redis), no live
// stack. Green-on-empty. Where docker is absent the evals self-skip (pytest exit 0) → green-or-skip;
// where docker exists they must PASS. Fails loud with a trimmed message.
function gateStack() {
  const pkgs = walkDirs().filter((d) =>
    existsSync(join(d, "pyproject.toml")) && existsSync(join(d, "tests")) &&
    readdirSync(join(d, "tests")).some((f) => /^test_stack_.*\.py$/.test(f))
  );
  if (!pkgs.length) { console.log("  ✓ gate:stack — no stack-eval packages yet (green-on-empty)"); return true; }
  for (const d of pkgs) {
    try { execSync("uv run pytest -q tests", { cwd: d, stdio: "pipe" }); }
    catch (e) { return fail([`stack-eval ${rel(d)}:\n${errText(e).slice(-2000)}`]); }
  }
  console.log(`  ✓ gate:stack — ${pkgs.length} backing-stack eval package(s) · testcontainers green-or-skip`);
  return true;
}

// gate:compose (P5) — the autonomous stack-readiness proof: bring up the REAL meetings/shared/deploy/compose stack
// and prove it is ready to run the vexa bot. The harness (meetings/shared/deploy/compose/tests/stack_test.py, driven
// by bin/stack-test) owns the full up→prove→down(-v) lifecycle; this gate just dispatches it.
// GREEN-OR-SKIP like gate:stack: detect docker (`docker info`); if absent → print a skip line +
// return green. GREEN-ON-EMPTY if the compose file is missing. When docker IS present it runs the
// ALWAYS-ON proof subset (health · auth surface · transcript dataflow · recording→storage · max-bots ·
// continue_meeting · join-retry-wiring) and fails LOUD on any assertion. The real bot-spawn proof
// (steps 3·6a — a live vexaai/vexa-bot:dev container reaching `joining`) is opt-in behind COMPOSE_BOT=1
// (slow/flaky for a routine gate), runnable via `make -C meetings/shared/deploy/compose stack-test-bot`.
function gateCompose() {
  const composeFile = join(ROOT, "meetings", "shared", "deploy", "compose", "docker-compose.yml");
  const runner = join(ROOT, "meetings", "shared", "deploy", "compose", "bin", "stack-test");
  if (!existsSync(composeFile)) { console.log("  ✓ gate:compose — no compose stack yet (green-on-empty)"); return true; }
  try { execSync("docker info", { stdio: "pipe" }); }
  catch { console.log("  ✓ gate:compose — docker not available → skip (green-or-skip)"); return true; }
  if (!existsSync(runner)) return fail([`gate:compose — compose stack present but no readiness proof (meetings/shared/deploy/compose/bin/stack-test missing)`]);
  try { execFileSync("bash", [runner], { stdio: "pipe", env: { ...process.env, COMPOSE_DYNAMIC_PORTS: process.env.COMPOSE_DYNAMIC_PORTS || "1" } }); }
  catch (e) { return fail([`compose stack-readiness proof:\n${errText(e).slice(-3000)}`]); }
  console.log("  ✓ gate:compose — REAL compose stack proven bot-ready (health·auth·transcript·recording·control-plane)");
  return true;
}

// gate:compose-stress — the control plane under CONCURRENT load (N mock bots at once): enforcement
// holds (max-bots never overspills), every FSM reaches terminal under contention. OPT-IN + green-or-skip:
// runs ONLY when COMPOSE_STRESS=1 (heavy → not in the routine `all`; `all` skips it green). Set
// MOCK_BOT=1 + BROWSER_IMAGE=mock-bot:dev too; delegates to the same real-stack runner (stress_test.py
// runs as part of the session). On a shared host pass COMPOSE_PROJECT + STORAGE_HOST_PORT to isolate.
function gateComposeStress() {
  if (process.env.COMPOSE_STRESS !== "1") {
    console.log("  ✓ gate:compose-stress — opt-in (COMPOSE_STRESS=1 + MOCK_BOT=1 + BROWSER_IMAGE=mock-bot:dev) → skip");
    return true;
  }
  return gateCompose();   // COMPOSE_STRESS=1 makes meetings/shared/deploy/compose/tests/stress_test.py run on the live stack
}

// gate:compose-chaos (P18) — the control plane RECOVERS from injected dependency faults (a redis/meeting-api
// blip via docker pause/unpause): the FSM still reaches a clean terminal (retry/backoff), never a silent
// stall (P18). OPT-IN + green-or-skip: runs ONLY when COMPOSE_CHAOS=1 (heavy; not in the routine `all`).
// Set MOCK_BOT=1 + BROWSER_IMAGE=mock-bot:dev; delegates to the same real-stack runner (chaos_test.py).
function gateComposeChaos() {
  if (process.env.COMPOSE_CHAOS !== "1") {
    console.log("  ✓ gate:compose-chaos — opt-in (COMPOSE_CHAOS=1 + MOCK_BOT=1 + BROWSER_IMAGE=mock-bot:dev) → skip");
    return true;
  }
  return gateCompose();   // COMPOSE_CHAOS=1 makes meetings/shared/deploy/compose/tests/chaos_test.py run on the live stack
}

// gate:node — build + unit-test every workspace TS package via turbo (mirrors gate:python)
function gateNode() {
  const pkgs = packageDirs().filter((d) => {
    try { return !!JSON.parse(readFileSync(join(d, "package.json"), "utf8")).scripts?.build; }
    catch { return false; }
  });
  if (!pkgs.length) { console.log("  ✓ gate:node — no buildable packages yet (green-on-empty)"); return true; }
  try { execSync("npx turbo run build test --output-logs=errors-only", { cwd: ROOT, stdio: "pipe" }); }
  catch (e) { return fail([`turbo build/test:\n${errText(e).slice(-2000)}`]); }
  console.log(`  ✓ gate:node — ${pkgs.length} package(s) · build + test green`);
  return true;
}

// gate:eval-baseline (P19) — the live-meeting eval is a standing, REUSABLE instrument: the
// bot-eval verdict oracle self-test (meetings/bot/eval/verify.sh — clean→PASS, misattr→FAIL→brick)
// passes OFFLINE, and the recorded ground truth (meetings/shared/checks/eval/BASELINE.md) exists. This gates that the
// instrument is ready + calibrated; the live L4 SCORING (the bot on a real meeting ≥ BASELINE) is the
// human-gated run (B:V1), reproduced offline on red via gate:replay. Green-on-empty before the harness lands.
function gateEvalBaseline() {
  const verify = join(ROOT, "meetings", "bot", "eval", "verify.sh");
  const baseline = join(ROOT, "meetings", "shared", "checks", "eval", "BASELINE.md");
  if (!existsSync(verify)) { console.log("  ✓ gate:eval-baseline — no worker-eval harness yet (green-on-empty)"); return true; }
  if (!existsSync(baseline)) return fail(["gate:eval-baseline — meetings/shared/checks/eval/BASELINE.md (recorded L4 ground truth) missing"]);
  try { execFileSync("bash", [verify], { cwd: ROOT, stdio: "pipe" }); }
  catch (e) { return fail([`eval-baseline oracle self-test:\n${errText(e).slice(-1500)}`]); }
  console.log("  ✓ gate:eval-baseline — worker-L4 eval oracle self-test passes + BASELINE.md recorded (reusable instrument; live score is B:V1)");
  return true;
}

// gate:licenses (P17) — every resolved dep is OSS-licence-clean (FINOS Cat A/B/X), npm and Python.
// npm: pnpm's built-in licence index (no added dependency to vet — itself a P17 win). Python: every
// package a Dockerfile installs, from the uv.lock it syncs and the pip lines it runs, against the
// reviewed shared/docs/licenses/python-licenses.json (shared/checks/release/python-licenses.mjs). Cat A (permissive) passes;
// Cat B (MPL/EPL/CDDL/OFL) must be listed in shared/docs/licenses/license-exceptions.json; Cat X (GPL/LGPL/AGPL/SSPL/BSL/…)
// and any unclassified licence fail the build.
// FINOS licence classifier (ADR-0004), shared by gate:licenses (npm/py deps) and gate:image-licenses
// (baked apt packages + pinned container images). The categories are FINOS's own list
// (community.finos.org, "License Categories"): LGPL is Category X there, beside GPL and AGPL, and CDDL
// and OFL are Category B. Creative Commons splits three ways: CC-BY is A, CC-BY-SA is B, and CC-BY-NC and
// CC-BY-ND, which forbid commercial use or sharing adapted material, are X. Cat X is also where Redis
// ≥7.4's RSALv2/SSPLv1 lands — the exact class #653 keeps out of our images. The allow-list of `.github/workflows/fast.yml`'s dependency review is held to this
// classifier by shared/checks/tests/gates.test.mjs: every licence it allows must classify A or B here.
const LICENSE_A = [/^MIT/, /^Apache-2\.0/i, /^BSD\b/, /^BSD-/, /^ISC/, /^0BSD/, /^Unlicense/, /^CC0-/, /^CC-BY-\d/, /^Python-2\.0/, /^PSF-2\.0$/, /^PostgreSQL$/i, /^BlueOak/, /^Zlib/i, /^MIT-0/, /^WTFPL/i];
const LICENSE_B = [/^MPL/i, /^EPL/i, /^CDDL/i, /^OFL-/i, /^SIL OPEN FONT LICENSE/i, /^CC-BY-SA-/i];   // weak copyleft — needs a logged exception
const LICENSE_X = [/^CC-BY-(NC|ND)/i, /GPL/i, /AGPL/i, /SSPL/i, /\bBSL\b/i, /Business Source/i, /Elastic-/i, /Commons.?Clause/i, /Proprietary/i, /UNLICENSED/, /\bRSALv?\d/i, /Redis Source Available/i];
// One licence NAME, matched whole. → "A" | "B" | "X" | "?"; see classifyLicense for expressions.
function classifyTerm(lic) {
  if (LICENSE_A.some((re) => re.test(lic))) return "A";
  if (LICENSE_B.some((re) => re.test(lic))) return "B";
  if (LICENSE_X.some((re) => re.test(lic))) return "X";
  return "?";
}
// → "A" (permissive, passes) | "B" (weak-copyleft, needs a logged exception) | "X" (forbidden) | "?" (unclassified)
//
// AN SPDX DISJUNCTION IS A CHOICE WE MAKE, so the expression is as clean as its cleanest option:
// `(MPL-2.0 OR Apache-2.0)` — how dompurify, and therefore every mermaid diagram, reaches us —
// is taken under Apache-2.0 and is Cat A. Matched as a whole string it was none of A, B or X (it
// starts with a paren), so it landed on "?" and failed the build. The single `/OR CC0-1.0/` pattern
// that used to sit in LICENSE_A was this same rule, hand-written for one package; it is gone
// because the general one subsumes it.
//
// AN `AND` BINDS US TO EVERY TERM AT ONCE, so a conjunction is as restrictive as its most restrictive
// term: `MPL-2.0 AND MIT` (tqdm) is Cat B, `Apache-2.0 AND LGPL-3.0-or-later` is Cat X, and a term
// nobody has classified leaves the whole conjunction unclassified. Matched as a whole string, the
// leading term decided alone — `Apache-2.0 AND LGPL-3.0-or-later` read as Cat A.
const CAT_RANK = { A: 0, B: 1, "?": 2, X: 3 };
function classifyConjunction(expr) {
  const terms = expr.replace(/^\(\s*|\s*\)$/g, "").split(/\s+AND\s+/i).map((t) => t.trim());
  if (terms.length < 2) return classifyTerm(expr);
  return terms.map(classifyTerm).reduce((w, c) => (CAT_RANK[c] > CAT_RANK[w] ? c : w), "A");
}
function classifyLicense(lic) {
  const terms = String(lic).replace(/^\(\s*|\s*\)$/g, "").split(/\s+OR\s+/i).map((t) => t.trim());
  if (terms.length < 2) return classifyConjunction(String(lic));
  const cats = terms.map(classifyConjunction);
  return cats.includes("A") ? "A" : cats.includes("B") ? "B" : cats.includes("X") ? "X" : "?";
}

// Every licence the dependency review in `.github/workflows/fast.yml` allows, classified here. → error strings.
function dependencyReviewDrift(root) {
  const wf = join(root, ".github", "workflows", "fast.yml");
  if (!existsSync(wf)) return [];
  const m = readFileSync(wf, "utf8").match(/^\s*allow-licenses:\s*>-?\s*\n((?:[ \t]+[^\s#][^\n]*\n?)+)/m);
  if (!m) return [`${rel(wf)}: no \`allow-licenses\` list found — the gate cannot hold it to the classifier`];
  const ids = m[1].split(/[,\s]+/).map((t) => t.trim()).filter(Boolean);
  return ids
    .map((id) => [id, classifyLicense(id)])
    .filter(([, cat]) => cat !== "A" && cat !== "B")
    .map(([id, cat]) => `${rel(wf)} allows ${id}, which this classifier puts in Cat ${cat} — dependency review must admit FINOS Categories A and B only`);
}

function gateLicenses() {
  let raw = "";
  // GATE_LICENSES_TREE=0 leaves the pnpm tree out: it is read from a full install, which the check of a
  // pull request does without (dependency review judges the packages the pull request adds, gates.yml
  // the whole tree). The npm lockfiles and the Python half need no install and always run.
  const tree = process.env.GATE_LICENSES_TREE !== "0";
  // A failed command with a report on stdout is judged by that report below; one with none has read nothing.
  if (tree) try { raw = execSync("pnpm licenses list --json", { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"], maxBuffer: 1 << 28 }).toString(); }
  catch (e) {
    raw = (e.stdout || "").toString();
    if (!raw.trim()) return fail([`\`pnpm licenses list --json\` failed and reported nothing (${errText(e).trim().slice(-400)}) — run \`pnpm install\` first`]);
  }
  // No resolved npm tree yet is green-on-empty for the npm half only; the Python half still runs.
  if (!raw.trim()) raw = "{}";
  let data; try { data = JSON.parse(raw); } catch { return fail(["`pnpm licenses list --json` returned non-JSON — run `pnpm install` first"]); }
  // pnpm answers a query it COULD NOT ANSWER with `{ "error": { code, message } }` on stdout —
  // valid JSON, shaped nothing like a licence index. Read it before the loop: without this the gate
  // dies on `pkgs.map is not a function`, which names nothing an operator can act on. The common way
  // in is a store that has never seen a newly-locked package (a worktree where `pnpm install` has
  // not run since the lockfile grew). "Cannot read the tree" is a FAILURE, not green-on-empty — the
  // gate has verified nothing.
  //
  // SHAPE CHECK, before the npm-lockfile fold below writes into `data` (Vexa-ai/vexa#1906). A licence
  // index is a plain object whose every value is a package list. Anything else (the error object, an
  // array, null, a bare value, or an entry that is not a list) leaves the gate nothing to judge, so it
  // fails with pnpm's own words and the step that fixes it, instead of crashing on
  // `pkgs.map is not a function` or printing half of pnpm's message.
  const INSTALL_HINT = "run `pnpm install` first";
  if (data === null || typeof data !== "object" || Array.isArray(data) || "error" in data) {
    const err = data && typeof data === "object" && !Array.isArray(data) ? data.error : undefined;
    const said = err && typeof err === "object"
      ? [err.code, err.message].filter(Boolean).join(": ")
      : (typeof err === "string" ? err : "");
    return fail([`\`pnpm licenses list --json\` failed: ${said || "unexpected output shape"} — ${INSTALL_HINT}`]);
  }
  const notLists = Object.entries(data).filter(([, pkgs]) => !Array.isArray(pkgs)).map(([lic]) => lic);
  if (notLists.length) {
    return fail(notLists.map((lic) => `licence entry "${lic}" from \`pnpm licenses list --json\` is not a package list — ${INSTALL_HINT}`));
  }
  // THE npm PROJECTS OUTSIDE THE pnpm TREE (shared/checks/release/npm-locks.mjs). The dashboard's images install from
  // meetings/clients/dashboard/package-lock.json with `npm ci`, whose overrides differ from pnpm's, so the pnpm
  // index does not describe them. Each such lock is folded into the same index and classified by
  // the same rules, exceptions included.
  let lockInv;
  try { lockInv = npmLockInventory(ROOT); }
  catch (e) { return fail([`npm lockfiles: could not be read — ${errText(e).slice(0, 400)}`]); }
  let lockAdded = 0;
  for (const p of lockInv.packages) {
    const list = (data[p.license] ||= []);
    // A Cat X package is kept whatever else shares its name: its row below admits one version in one lock.
    if (classifyLicense(p.license) !== "X" && list.some((q) => q.name === p.name)) continue;
    list.push({ name: p.name, versions: [p.version], from: p.locks, lock: true });
    lockAdded++;
  }
  const exFile = join(ROOT, "shared/docs/licenses/license-exceptions.json");
  const exFileData = existsSync(exFile) ? JSON.parse(readFileSync(exFile, "utf8")) : {};
  // npm rows only: a `"ecosystem": "pypi"` row is the Python half's, matched by exact name there.
  const exceptions = (exFileData.categoryB || []).filter((e) => (e.ecosystem || "npm") === "npm");
  // A package that DECLARES NO LICENCE AT ALL is reported by pnpm as "Unknown". That is not a
  // licence to classify — it is a package.json field somebody left out — so the only honest
  // resolution is a human reading the licence file the package actually ships and recording what it
  // says. `undeclared` is that record; anything not in it still fails, exactly as Cat B does.
  const undeclared = exFileData.undeclared || [];
  // An interim row admits one exact version of a Category X package in one npm lock, until the package or
  // the lock is gone. It never covers another version, another lock or the pnpm tree.
  const interim = (exFileData.interimCategoryX || []).filter((e) => e.ecosystem === "npm");
  const admittedX = (p, lic) => p.lock === true && p.from.every((f) => interim.some((e) =>
    p.name.startsWith(e.package) && e.version === p.versions[0] && e.license === lic && e.lock === f));
  const listedIn = (list, name) => list.some((e) => name === e.package || name.startsWith(e.package));
  const excepted = (name) => listedIn(exceptions, name);
  const bad = [], flagged = [];
  // A categoryB row holds FINOS Category B only. LGPL is Category X (ADR-0004, amended 2026-10-10), so an
  // LGPL row here would be a Cat X licence admitted by exception, which P17 forbids.
  for (const r of exFileData.categoryB || []) {
    const cat = classifyLicense(r.license || "");
    if (cat !== "B") bad.push(`shared/docs/licenses/license-exceptions.json categoryB row "${r.package}" is ${r.license || "(no licence)"}, Cat ${cat} — a categoryB row may hold Category B only (MPL/EPL/CDDL/OFL)`);
  }
  for (const [lic, pkgs] of Object.entries(data)) {
    const names = pkgs.map((p) => p.name);
    const cat = classifyLicense(lic);
    if (cat === "A") continue;
    if (cat === "B") {
      const unlisted = names.filter((n) => !excepted(n));
      if (unlisted.length) bad.push(`Cat-B ${lic} needs an entry in shared/docs/licenses/license-exceptions.json: ${unlisted.join(", ")}`);
      else flagged.push(`${lic} (${names.join(", ")})`);
      continue;
    }
    if (cat === "X") {
      const forbidden = pkgs.filter((p) => !admittedX(p, lic)).map((p) => p.name);
      if (forbidden.length) bad.push(`FORBIDDEN (Cat X) ${lic}: ${forbidden.join(", ")} — replace this dependency`);
      else flagged.push(`${lic} (${names.join(", ")}, interim)`);
      continue;
    }
    if (lic === "Unknown") {
      const unlisted = names.filter((n) => !listedIn(undeclared, n));
      if (unlisted.length) bad.push(`no licence declared by: ${unlisted.join(", ")} — read the package's own licence file and log it in shared/docs/licenses/license-exceptions.json (undeclared), or replace the dep`);
      else flagged.push(`undeclared (${names.join(", ")})`);
      continue;
    }
    bad.push(`unclassified licence "${lic}": ${names.join(", ")} — classify it in shared/checks/gates.mjs or replace the dep`);
  }
  // DEPENDENCY REVIEW READS THE SAME CATEGORIES. Its `allow-licenses` list is the pull-request-time
  // copy of this policy (GitHub's dependency graph, the diff only); every licence it admits must be
  // Cat A or B here, so the two can never disagree about a category again (they did about LGPL).
  bad.push(...dependencyReviewDrift(ROOT));
  let py;
  try { py = checkPythonLicenses(ROOT, classifyLicense); }
  catch (e) { return fail([...bad, `Python licences: the checker itself failed — ${errText(e).slice(0, 800)}`]); }
  bad.push(...py.errs);
  if (bad.length) return fail(bad);
  const total = Object.values(data).reduce((n, p) => n + p.length, 0);
  console.log(`  ✓ gate:licenses — ${total} npm deps OSS-clean${tree ? "" : " (the pnpm tree was left out)"}, ${lockAdded} of them only in ${lockInv.locks.join(", ") || "no npm lockfile"} (Cat A${flagged.length ? `; ${flagged.length} by logged exception: ${flagged.join("; ")}` : ""})`);
  console.log(`  ✓ gate:licenses — ${py.total} Python packages from ${py.installs} install line(s) in ${py.dockerfiles} Dockerfile(s) OSS-clean against ${PY_LICENSE_INDEX} (Cat A${py.flagged.length ? `; ${py.flagged.length} by logged exception: ${py.flagged.join("; ")}` : ""})`);
  return true;
}

// gate:image-licenses (P17, #653) — the packaging-side complement to gate:licenses. That gate scans the
// npm/py DEPENDENCY tree; it is blind to two license surfaces the project actually ships, the class the
// #653 audit exposed — "the thing we ship is not the thing the gate checks":
//   (1) third-party container images the repository PINS (shared/checks/release/pinned-images.mjs: every compose file
//       and Helm chart under meetings/shared/deploy/, every tracked Dockerfile's FROM, `docker run` in meetings/shared/deploy/ scripts and
//       Makefiles, Makefile `*_IMAGE` variables) — user-pulled sidecars and base images. Each is DECLARED in shared/docs/licenses/image-licenses.json; an undeclared pin fails (the "green gate ships
//       an un-audited component" hole); a non-permissive licence (e.g. a source-available Redis ≥7.4
//       RSALv2/SSPL, or AGPL MinIO) requires a logged `reason`, so it is a reviewed decision, never silent.
//   (2) components BAKED INTO a published vexaai/* image (`bundled`) — redistribution, so strict: Cat A
//       (or Cat-B with a reason); Cat X always fails. This is the rung that keeps source-available Redis
//       out of the Apache-2.0 Lite image. Plus a concrete guard: Lite must not `apt install redis-server`
//       (jammy's 6.0.16 — the parity trap #653 moved off of; use the Valkey source-build).
// System apt tools (ffmpeg/x11vnc/pulseaudio …) are mere-aggregation in a container image, not code we
// link or redistribute as our own — out of scope here, tracked by the SBOM, not license-gated.
function gateImageLicenses() {
  const manFile = join(ROOT, "shared/docs/licenses/image-licenses.json");
  if (!existsSync(manFile)) { console.log("  ✓ gate:image-licenses — no manifest yet (green-on-empty)"); return true; }
  const man = JSON.parse(readFileSync(manFile, "utf8"));
  const declaredImages = new Map((man.images || []).map((e) => [e.name, e]));
  const bad = [], flagged = [];

  // (1) third-party image pins, discovered across the repository (shared/checks/release/pinned-images.mjs, which the
  //     CVE-scanning workflow reads too, so the scanned list and the audited list are one list).
  const foundImages = collectPinnedImages(ROOT);

  for (const [name, { ref, source }] of foundImages) {
    const e = declaredImages.get(name);
    if (!e) { bad.push(`undeclared pinned image "${ref}" in ${source} — add it to shared/docs/licenses/image-licenses.json (images[]) with its SPDX licence`); continue; }
    const cat = classifyLicense(e.license);
    if (cat === "?") bad.push(`image "${name}": unclassified licence "${e.license}" — classify it or replace the image`);
    else if (cat === "A") { /* clean */ }
    else if (!e.reason) bad.push(`image "${name}" is ${e.license} (Cat ${cat}) but has no \`reason\` — a non-permissive pinned image must carry a logged rationale (why it's acceptable / not redistributed)`);
    else flagged.push(`${name} (${e.license}, Cat ${cat}: ${e.reason.slice(0, 48)}…)`);
  }

  // (2) bundled components baked into a published image — strict (redistribution).
  for (const e of (man.bundled || [])) {
    const cat = classifyLicense(e.license);
    if (cat === "X") bad.push(`FORBIDDEN (Cat X) bundled "${e.name}": ${e.license} — a source-available/non-OSS component cannot ship inside ${e.artifact || "a vexaai/* image"} (#653)`);
    else if (cat === "?") bad.push(`bundled "${e.name}": unclassified licence "${e.license}" — classify it`);
    else if (cat === "B" && !e.reason) bad.push(`bundled "${e.name}" is Cat-B (${e.license}) with no \`reason\``);
    else if (cat !== "A") flagged.push(`bundled ${e.name} (${e.license})`);
  }

  // (3) concrete #653 guard — the Lite parity trap: apt-installed redis-server (jammy 6.0.16, no XAUTOCLAIM).
  const lite = join(ROOT, "meetings", "shared", "deploy", "lite", "Dockerfile.lite");
  // `[^&]*?` scopes the match to the install statement's package list (it terminates at the first `&&`),
  // so a comment MENTIONING redis-server later in the file never trips the guard — only a real package does.
  // `apt(?:-get)?` covers both the `apt-get install` and the bare `apt install` forms.
  if (existsSync(lite) && /\bapt(?:-get)? install\b[^&]*?\bredis-server\b/.test(readFileSync(lite, "utf8")))
    bad.push("Lite bakes `apt install redis-server` (jammy 6.0.16 — no XAUTOCLAIM, the #653 parity trap). Use the Valkey source-build stage (BSD-3, XAUTOCLAIM) instead.");

  // (4) The dashboard ships without sharp. next loads sharp, and through it the LGPL-3.0-or-later
  //     @img/sharp-libvips-* binary, only for the image optimizer, which next.config.ts turns off, and
  //     package.json points sharp at a stand-in (no-image-backend, byte-held to the bot's by the parity
  //     fact no-image-backend-dashboard). The two halves are checked together: the stand-in with the
  //     optimizer on breaks /_next/image, and the real sharp installs a binary nothing loads.
  const dash = join("meetings", "clients", "dashboard");
  const dashConfig = join(ROOT, dash, "next.config.ts");
  if (existsSync(dashConfig) && !/\bimages:\s*\{\s*unoptimized:\s*true\b/.test(readFileSync(dashConfig, "utf8")))
    bad.push("meetings/clients/dashboard/next.config.ts no longer sets `images: { unoptimized: true }` — the dashboard installs a stand-in for sharp, which the image optimizer needs. Turn the optimizer back off");
  const dashLock = join(ROOT, dash, "package-lock.json");
  if (existsSync(dashLock)) {
    const pk = JSON.parse(readFileSync(dashLock, "utf8")).packages || {};
    const natives = Object.keys(pk).filter((k) => /(^|\/)node_modules\/@img\/sharp-/.test(k));
    if (natives.length)
      bad.push(`meetings/clients/dashboard/package-lock.json locks ${natives.map((k) => k.replace(/^.*node_modules\//, "")).join(", ")} — libvips (LGPL, FINOS Category X) is back in the dashboard's installs. sharp must resolve to the stand-in: package.json "sharp": "file:./no-image-backend" with the override "$sharp"`);
    if (pk["node_modules/sharp"]?.resolved !== "no-image-backend" || pk["node_modules/sharp"]?.link !== true)
      bad.push("meetings/clients/dashboard/package-lock.json does not resolve sharp to ./no-image-backend — the real sharp, and libvips with it, would install for next");
  }

  // (5) …and the bot ships without it too. @huggingface/transformers imports sharp at module scope for
  //     its IMAGE pipeline, which the audio-only mixed lane never reaches, so pnpm-workspace.yaml
  //     overrides sharp with meetings/bot/modules/no-image-backend (a stand-in that throws a typed
  //     ImageBackendAbsent). Any @img/sharp-* package back in pnpm-lock.yaml is libvips back in
  //     vexaai/vexa-bot and vexaai/vexa-lite.
  const pnpmLock = join(ROOT, "pnpm-lock.yaml");
  if (existsSync(pnpmLock)) {
    const lockText = readFileSync(pnpmLock, "utf8");
    const natives = [...new Set([...lockText.matchAll(/^ {2}'?(@img\/sharp-[a-z0-9-]+)@/gm)].map((m) => m[1]))];
    if (natives.length)
      bad.push(`pnpm-lock.yaml locks ${natives.join(", ")} — libvips (LGPL-3.0-or-later) is back in the bot images. sharp must resolve to the stand-in: pnpm-workspace.yaml overrides "sharp": "link:./meetings/bot/modules/no-image-backend"`);
    if (!/^ {2}sharp: link:(?:\.\/)?meetings\/bot\/modules\/no-image-backend$/m.test(lockText))
      bad.push("pnpm-lock.yaml does not override sharp with meetings/bot/modules/no-image-backend — the real sharp, and libvips with it, would install for @huggingface/transformers");
  }

  // (7) How every tracked Dockerfile gets its bytes (D-3, D-4, D-5). A base or `COPY --from` image from
  //     outside the repository is pinned by digest, so a build runs reviewed bytes; nothing is piped
  //     from the network into a shell; nothing is pip-installed beside the lock (only uv itself, the
  //     tool that installs the lock, and what --require-hashes holds to its bytes as a lock does); and uv is at least the release that fixed its advisories.
  bad.push(...dockerfileSupplyChain(ROOT));

  if (bad.length) return fail(bad);
  console.log(`  ✓ gate:image-licenses — ${foundImages.size} pinned image(s) + ${(man.bundled || []).length} bundled component(s) declared & audited${flagged.length ? ` (${flagged.length} non-A by logged reason: ${flagged.join("; ")})` : ""}`);
  return true;
}

// The first uv release with no open advisory: 0.11.15 fixed the two that affected 0.9.22 (D-4).
const UV_FLOOR = [0, 11, 15];
const versionAtLeast = (v, floor) => {
  const parts = v.split(".").map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < floor.length; i++) if ((parts[i] || 0) !== floor[i]) return (parts[i] || 0) > floor[i];
  return true;
};
export function dockerfileSupplyChain(root) {
  const errs = [];
  for (const f of trackedFiles(root).filter(isDockerfile)) {
    const text = readFileSync(join(root, f), "utf8");
    const stages = new Set();
    const args = new Map();
    const syntax = /^#\s*syntax\s*=\s*(\S+)/i.exec(text)?.[1];
    if (syntax && !/@sha256:[0-9a-f]{64}$/.test(syntax)) errs.push(`${f}: # syntax=${syntax} is not pinned by digest — it is the program that makes the image`);
    const logical = text.replace(/\\\r?\n/g, " ").split(/\r?\n/);
    for (const line of logical) {
      const arg = line.match(/^\s*ARG\s+([A-Za-z_]\w*)=["']?([^\s"']*)/i);
      if (arg) { args.set(arg[1], arg[2]); continue; }
      const sub = (r) => r.replace(/\$\{?([A-Za-z_]\w*)\}?/g, (m, n) => (args.has(n) ? args.get(n) : m));
      const from = line.match(/^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?/i);
      const copyFrom = line.match(/^\s*COPY\s+(?:--\S+\s+)*?--from=(\S+)/i);
      const ref = from ? sub(from[1]) : copyFrom ? sub(copyFrom[1]) : null;
      if (from && from[2]) stages.add(from[2].toLowerCase());
      if (ref && !stages.has(ref.toLowerCase()) && !/^\d+$/.test(ref) && !/^(vexa|vexaai)\//.test(ref)
          && (ref.includes("/") || ref.includes(":")) && !/@sha256:[0-9a-f]{64}$/.test(ref))
        errs.push(`${f}: ${from ? "FROM" : "COPY --from"} ${ref} is not pinned by digest — pin it (@sha256:…) so the build runs reviewed bytes`);
      if (!/^\s*RUN\b/i.test(line)) continue;
      if (/\b(curl|wget)\b[^|;&]*\|\s*(env\s+[^|;&]*?)?\b(ba|z|da)?sh\b/.test(line))
        errs.push(`${f}: a RUN pipes a download into a shell — fetch a pinned artifact and check its SHA-256, or copy it from a digest-pinned image`);
      for (const m of line.matchAll(/\b(?:uv\s+pip|pip3?)\s+install\b([^&;|]*)/g)) {
        const fetched = /:\/\/|git\+|\$/.test(m[1]);   // a list from elsewhere brings its own hashes; a variable does not say what it is
        const pkgs = m[1].split(/\s+/).filter((t) => t && (fetched || !t.startsWith("-")) && !t.startsWith("/"));
        const others = pkgs.filter((t) => !/^["']?uv==/.test(t) && t !== "--no-cache-dir");
        const held = /(^|\s)--require-hashes(\s|$)/.test(m[1]) && !fetched;
        if (others.length && !held) errs.push(`${f}: installs ${others.join(" ")} beside the lock — put it in the project's uv.lock (a dependency group) and \`uv sync\` it`);
        for (const t of pkgs) {
          const uv = t.match(/^["']?uv==([\d.]+)/);
          if (uv && !versionAtLeast(uv[1], UV_FLOOR)) errs.push(`${f}: uv==${uv[1]} is older than ${UV_FLOOR.join(".")}, which fixed its advisories`);
        }
      }
      for (const m of line.matchAll(/astral-sh\/uv\/releases\/download\/\$\{?(\w+)\}?|astral-sh\/uv\/releases\/download\/([\d.]+)/g)) {
        const v = m[2] || args.get(m[1]) || "";
        if (!versionAtLeast(v, UV_FLOOR)) errs.push(`${f}: uv ${v || "(unresolved)"} is older than ${UV_FLOOR.join(".")}, which fixed its advisories`);
      }
    }
  }
  return errs;
}

// gate:runtime-parity (P17, #653 · catches the #636/#637 class) — asserts the cache/stream commands
// the CODE calls are supported by the engine version EVERY deploy surface pins. #636 shipped because
// Lite's jammy apt redis (6.0.16) lacks XAUTOCLAIM while the collector calls it: code assumed a backend
// capability the shipped backend lacked. This gate closes that rung with no human in the loop.
//   used commands  ← grep core/** for `.<cmd>(` against the floor table below
//   surface version← compose/helm `image:` pins + Lite (apt redis-server ⇒ jammy 6.0; else ARG VALKEY_VERSION)
//   assert         ← every surface's redis-equivalent command era ≥ the highest used command's floor
// Floors are the Redis version each command shipped in (Valkey ≥7.2 implements the whole surface we use).
const COMMAND_FLOORS = {                                                          // command → [major, minor] introduced
  xadd: [5, 0], xreadgroup: [5, 0], xack: [5, 0], xpending: [5, 0], xtrim: [5, 0], xlen: [5, 0],
  xclaim: [5, 0], xread: [5, 0], xrange: [5, 0], xinfo: [5, 0], xautoclaim: [6, 2],   // XAUTOCLAIM is the load-bearing floor (#636)
  zadd: [1, 2], zrange: [1, 2], zrangebyscore: [1, 2], zrem: [1, 2],
  lpush: [1, 0], rpush: [1, 0], brpop: [2, 0], blpop: [2, 0], sadd: [1, 0], smembers: [1, 0],
  publish: [2, 0], subscribe: [2, 0], hset: [2, 0], setex: [2, 0], expire: [1, 0],
};
const verNum = ([maj, min]) => maj * 100 + min;
const verStr = (n) => `${Math.floor(n / 100)}.${n % 100}`;                        // 602 → "6.2" (major.minor encoding)
// the Redis command-set version a pinned surface supports. Valkey ≥7.2 forked Redis 7.2.4 and carries
// the full command surface we use (incl XAUTOCLAIM) → treat as Redis 7.4-equivalent; stock Redis → itself.
function redisCommandEra(engine, ver) {
  if (engine === "valkey") return verNum(ver[0] > 7 || (ver[0] === 7 && ver[1] >= 2) ? [7, 4] : ver);
  return verNum(ver);
}
const parseTag = (tag) => { const p = tag.replace(/-alpine$/, "").split("."); return [parseInt(p[0], 10) || 0, parseInt(p[1], 10) || 0]; };
function gateRuntimeParity() {
  const compose = join(ROOT, "meetings", "shared", "deploy", "compose", "docker-compose.yml");
  const values = join(ROOT, "meetings", "shared", "deploy", "helm", "charts", "vexa", "values.yaml");
  const lite = join(ROOT, "meetings", "shared", "deploy", "lite", "Dockerfile.lite");
  if (![compose, values, lite].some(existsSync)) { console.log("  ✓ gate:runtime-parity — no deploy surfaces yet (green-on-empty)"); return true; }

  // used commands: grep the Python core for `.<cmd>(` against the floor table
  const used = new Set();
  try {
    const hits = execSync(`grep -rhoiE "\\.(${Object.keys(COMMAND_FLOORS).join("|")})\\(" meetings brain --include="*.py"`, { cwd: ROOT, stdio: ["ignore", "pipe", "ignore"] }).toString();
    for (const m of hits.matchAll(/\.([a-z]+)\(/gi)) if (COMMAND_FLOORS[m[1].toLowerCase()]) used.add(m[1].toLowerCase());
  } catch { /* grep exit 1 = no matches: no commands used, gate is vacuously green below */ }
  if (!used.size) { console.log("  ✓ gate:runtime-parity — no cache/stream commands called by the services yet (green-on-empty)"); return true; }
  const floorCmd = [...used].reduce((a, c) => verNum(COMMAND_FLOORS[c]) > verNum(COMMAND_FLOORS[a]) ? c : a);
  const floor = verNum(COMMAND_FLOORS[floorCmd]);

  // each surface's pinned engine + version
  const surfaces = [];
  const imgOf = (file, label) => {
    if (!existsSync(file)) return;
    const m = readFileSync(file, "utf8").match(/image:\s*["']?(valkey\/valkey|redis):([\w.-]+)/);
    if (m) surfaces.push({ label, engine: m[1] === "redis" ? "redis" : "valkey", ver: parseTag(m[2]), ref: `${m[1]}:${m[2]}` });
  };
  imgOf(compose, "compose");
  imgOf(values, "helm");
  if (existsSync(lite)) {
    const txt = readFileSync(lite, "utf8");
    if (/\bapt(?:-get)? install\b[^&]*?\bredis-server\b/.test(txt)) surfaces.push({ label: "lite", engine: "redis", ver: [6, 0], ref: "apt redis-server (jammy 6.0.16)" });
    else { const a = txt.match(/ARG VALKEY_VERSION=([\d.]+)/); if (a) { const p = a[1].split("."); surfaces.push({ label: "lite", engine: "valkey", ver: [parseInt(p[0], 10), parseInt(p[1], 10) || 0], ref: `valkey ${a[1]} (source build)` }); } }
  }
  if (!surfaces.length) return fail(["gate:runtime-parity — no cache engine pin found on any deploy surface (compose/helm image: or Lite ARG VALKEY_VERSION)"]);

  const bad = [];
  for (const s of surfaces) {
    const era = redisCommandEra(s.engine, s.ver);
    if (era < floor) bad.push(`${s.label} pins ${s.ref} (Redis-command era ${verStr(era)}) but core calls ${floorCmd.toUpperCase()} (needs ≥ ${verStr(floor)}) — the #636 class: code assumes a backend capability this surface lacks`);
  }
  if (bad.length) return fail(bad);
  console.log(`  ✓ gate:runtime-parity — ${surfaces.length} surface(s) [${surfaces.map((s) => s.label).join(", ")}] support all ${used.size} used command(s); floor ${floorCmd.toUpperCase()} needs ≥ ${verStr(floor)}`);
  return true;
}

// gate:health (P18) — every long-running HTTP service answers a conforming liveness /health.
// Discovers Python service packages that build a FastAPI app; each MUST ship tests/test_health.py
// and it MUST pass (asserting GET /health → 200 {status:"ok", service}). A package with no
// app is correctly out of scope. NOT green-on-empty for a service that has an app but
// no health eval — that's a RED (a standing service with no liveness probe is a gap).
function gateHealth() {
  const svcs = pyPackages().filter(hasFastApiApp);
  if (!svcs.length) { console.log("  ✓ gate:health — no HTTP services yet (green-on-empty)"); return true; }
  const missing = svcs.filter((d) => !testsOf(d, /^test_health\.py$/).length);
  if (missing.length) return fail(missing.map((d) => `HTTP service exposes no liveness eval: ${rel(d)} has no test_health.py`));
  for (const d of svcs) {
    try { pytest(d, testsOf(d, /^test_health\.py$/)); }
    catch (e) { return fail([`health ${rel(d)}:\n${errText(e).slice(-1500)}`]); }
  }
  console.log(`  ✓ gate:health — ${svcs.length} HTTP service(s) answer a conforming /health`);
  return true;
}

// gate:access (P20) — the canAccess default-deny is PROVEN: at least one package ships
// tests/test_access.py and it passes (deny on the read paths, owner-allow). RED if absent — an
// unproven access layer is a security gap, not an empty no-op. Every `tests/test_access*.py` a
// package ships is run with it: each area that adds a refusal adds its deny vectors in
// `tests/test_access_<area>.py` beside its own suite.
const accessFiles = (d) => testsOf(d, /^test_access(_[a-z0-9_]+)?\.py$/);
function gateAccess() {
  const all = pyPackages();
  if (!all.some((d) => testsOf(d, /^test_access\.py$/).length)) return fail(["gate:access — no test_access.py anywhere (canAccess default-deny is unproven)"]);
  const pkgs = all.filter((d) => accessFiles(d).length);
  let files = 0;
  for (const d of pkgs) {
    const fs = accessFiles(d);
    files += fs.length;
    try { pytest(d, fs); }
    catch (e) { return fail([`access ${rel(d)}:\n${errText(e).slice(-1500)}`]); }
  }
  console.log(`  ✓ gate:access — ${files} access deny-test file(s) in ${pkgs.length} package(s) green (default-deny, P20)`);
  return true;
}

// gate:contract-conformance (P8) — the SHIPPED impl conforms to the sealed api.v1, BOTH directions.
// gate:schema proves goldens≡schema and gate:contract-version freezes the seal, but neither proves the
// RUNNING service implements the contract it serves — and it drifted BOTH ways (api.v1 declares routes
// meeting-api never implemented; the conformance harness drove a FAKE that masked it). This is the
// OFFLINE STRUCTURAL check, discovered by filename (mirrors gate:access), asserting per service:
//   • forward (impl ⊆ contract): every api.v1 route the real create_app() registers matches a declared
//     (path, method) — a route that drifts from the contract's spelling is a bug; and
//   • REVERSE (contract ⊆ impl, #591): for EVERY (path, method) the sealed api.v1 declares, the UNION of
//     the gateway edge + meeting-api it forwards to registers it, OR the route is audited in
//     meetings/shared/contracts/api.v1/KNOWN_GAPS.json (owned-elsewhere prefix / reasoned known-gap, each
//     reported LOUDLY). A sealed route that is renamed/dropped and NOT audited → RED, listed by name.
//   • golden RESPONSE-SHAPE: the frozen golden examples drive the REAL response so a field RENAME
//     (running_bots → running) fails, not just a path removal.
// The KNOWN_GAPS.json ledger is the audited exception path: adding a row is a deliberate, diff-visible
// change in the sealed contracts dir (it is NOT a *.schema.json, so it does not move the api.v1 seal hash).
// RED if the proof is absent — an ungated contract is the gap this closes.
function gateContractConformance() {
  const pkgs = pyPackages().filter((d) => testsOf(d, /^test_contract_conformance\.py$/).length);
  if (!pkgs.length) return fail(["gate:contract-conformance — no test_contract_conformance.py (api.v1↔impl conformance is unproven)"]);
  for (const d of pkgs) {
    try { pytest(d, testsOf(d, /^test_contract_conformance\.py$/)); }
    catch (e) { return fail([`contract-conformance ${rel(d)}:\n${errText(e).slice(-1500)}`]); }
  }
  console.log(`  ✓ gate:contract-conformance — ${pkgs.length} service(s) conform to the sealed api.v1 (impl⊆contract + contract⊆impl + golden shapes; gaps audited in KNOWN_GAPS.json)`);
  return true;
}

// gate:tracing (P18) — a synthetic multi-service request threads ONE trace_id through every
// hop's STRUCTURED log; every line conforms to logevent.v1; a freeform/untraced line fails. The
// logevent.v1 envelope must exist and the test_tracing.py eval must pass. RED if either is absent.
function gateTracing() {
  const hasLogevent = walkDirs().some((d) => /(^|\/)contracts\/logevent\.v\d+$/.test(rel(d).replace(/\\/g, "/")));
  if (!hasLogevent) return fail(["gate:tracing — logevent.v1 contract (the structured-log envelope) is missing"]);
  const pkgs = pyPackages().filter((d) => testsOf(d, /^test_tracing\.py$/).length);
  if (!pkgs.length) return fail(["gate:tracing — no test_tracing.py (distributed trace is unproven)"]);
  for (const d of pkgs) {
    try { pytest(d, testsOf(d, /^test_tracing\.py$/)); }
    catch (e) { return fail([`tracing ${rel(d)}:\n${errText(e).slice(-1500)}`]); }
  }
  console.log(`  ✓ gate:tracing — trace_id threads every hop; logs conform to logevent.v1`);
  return true;
}

// gate:replay (P8) — a stored captured-signal.v1/tape replays through the EXACT pipeline to
// its expected transcript, deterministically (same in ⇒ same out). Discovers any package exposing a
// `replay` script and runs it. RED if none — a replay loop with no proof is a gap. (Runs after
// gate:node so the pipeline dist it imports is freshly built.)
function gateReplay() {
  const pkgs = packageDirs().filter((d) => {
    try { return !!JSON.parse(readFileSync(join(d, "package.json"), "utf8")).scripts?.replay; }
    catch { return false; }
  });
  if (!pkgs.length) return fail(["gate:replay — no package exposes a `replay` harness (deterministic replay is unproven)"]);
  for (const d of pkgs) {
    try { execSync("pnpm run replay", { cwd: d, stdio: "pipe" }); }
    catch (e) { return fail([`replay ${rel(d)}:\n${errText(e).slice(-2000)}`]); }
  }
  console.log(`  ✓ gate:replay — ${pkgs.length} deterministic replay harness(es) green (same in ⇒ same out)`);
  return true;
}

// gate:telemetry (P18) — captured-signal.v1 + flagged-issue.v1 exist (their goldens conform
// via gate:schema), and the capture-bridge TelemetrySink tap is proven by src/telemetry/tests/telemetry.test.ts (a
// fed frame reaches the sink, conforms, round-trips through @vexa/capture-codec). RED if a contract
// or the tap test is absent. (Runs after gate:node for a fresh build.)
function gateTelemetry() {
  const need = ["captured-signal", "flagged-issue"];
  const miss = need.filter((n) => !walkDirs().some((d) => new RegExp(`(^|/)contracts/${n}\\.v\\d+$`).test(rel(d).replace(/\\/g, "/"))));
  if (miss.length) return fail(miss.map((n) => `gate:telemetry — ${n}.v1 contract is missing`));
  const taps = packageDirs().filter((d) => existsSync(join(d, "src", "telemetry", "tests", "telemetry.test.ts")));
  if (!taps.length) return fail(["gate:telemetry — no capture-bridge TelemetrySink unit test (src/telemetry/tests/telemetry.test.ts)"]);
  for (const d of taps) {
    try { execSync("pnpm exec tsx src/telemetry/tests/telemetry.test.ts", { cwd: d, stdio: "pipe" }); }
    catch (e) { return fail([`telemetry ${rel(d)}:\n${errText(e).slice(-2000)}`]); }
  }
  console.log(`  ✓ gate:telemetry — captured-signal.v1 + flagged-issue.v1 present; capture tap proven`);
  return true;
}

// gate:eval (P19) — the umbrella enforcer: EVERY essential path ships an
// offline eval harness. This is a PRESENCE/completeness check (a path with no harness is RED); the
// harnesses' PASS/FAIL is enforced by the per-language + per-path runner gates above. Delete any
// path's eval and this gate goes red — "the autonomous eval IS the bar" cannot silently regress.
function gateEval() {
  const PATHS = [
    ["core-stack",        /^test_stack_.*\.py$/,                        ["meetings/identity"]],
    ["observability",     /^test_tracing\.py$/,                         ["meetings/gateway/tests/conformance"]],
    ["runtime",           /^test_(store|restart|scheduler|enforcement|health|kernel|profiles).*\.py$/, ["meetings/runtime"]],
    ["identity-access",   /^test_access\.py$/,                          ["meetings/identity"]],
    ["meeting-lifecycle", /^test_.*(lifecycle|machine|receiver).*\.py$/, ["meetings/meeting-api"]],
    ["webhooks",          /^test_.*webhook.*\.py$/,                     ["meetings/meeting-api"]],
    ["scheduling",        /^test_sync.*\.py$/,                         ["meetings/meeting-api/vexa_meeting_api/schedule"]],
    ["api-surface",       /^test_api.*\.py$/,                           ["meetings/gateway/tests/conformance"]],
    ["ws-protocol",       /^test_.*ws.*\.py$/,                          ["meetings/gateway/tests/conformance"]],
    ["telemetry-tap",     /^telemetry\.test\.ts$/,                      ["meetings/bot"]],
    ["replay",            /^replay\.test\.ts$/,                         ["meetings/bot"]],
    ["bug-flag",          /^flag\.test\.mjs$/,                          ["meetings/shared/checks/eval"]],
  ];
  const missing = [];
  for (const [label, re, roots] of PATHS) {
    if (!roots.some((r) => findFile(join(ROOT, r), re))) missing.push(`${label} (no harness matching ${re} under ${roots.join(", ")})`);
  }
  if (missing.length) return fail(missing.map((m) => `essential path without an offline eval harness: ${m}`));
  console.log(`  ✓ gate:eval — all ${PATHS.length} essential paths ship an offline eval harness`);
  return true;
}

// gate:execution-env (ADR-0020) — the execution-target registry conforms. Planning resolves every stage's
// `Runs on:`/`Resources:` against this registry IN ADVANCE (the AGENTS.md rule); this gate is the mechanical
// half: the committed template (meetings/shared/deploy/execution-targets.example.json) MUST exist + conform to
// execution-targets.v1, and the gitignored real file (meetings/shared/deploy/execution-targets.json) is validated when present
// (CI sees only the template). Secrets are references only — enforced by the schema's secret_ref pattern (P14).
// GREEN-ON-EMPTY before the contract lands.
function gateExecutionEnv() {
  const v = join(ROOT, "meetings", "shared", "contracts", "execution-targets.v1", "validate.mjs");
  if (!existsSync(v)) { console.log("  ✓ gate:execution-env — no registry contract yet (green-on-empty)"); return true; }
  const example = join(ROOT, "meetings", "shared", "deploy", "execution-targets.example.json");
  if (!existsSync(example)) return fail(["gate:execution-env — committed template meetings/shared/deploy/execution-targets.example.json missing"]);
  const real = join(ROOT, "meetings", "shared", "deploy", "execution-targets.json");
  const files = [example, ...(existsSync(real) ? [real] : [])];
  try { execFileSync("node", [v, ...files.flatMap((f) => ["--file", f])], { stdio: "pipe" }); }
  catch (e) { return fail([`execution-env registry:\n${errText(e).slice(-1500)}`]); }
  console.log(`  ✓ gate:execution-env — ${files.length} registry file(s) conform to execution-targets.v1${existsSync(real) ? "" : " (template only — real registry gitignored/absent)"}`);
  return true;
}

// gate:dataflow (P23) — data-flow ownership, the dimension the rest of the suite did not model. The
// shared/docs/calm/architecture.calm.json registry (FINOS CALM) declares each data carrier's allowed writer-set and
// per-node controls. This gate: (a) checks the model is internally consistent; (b) enforces
// `render-only` controls — a reader must NOT re-derive a producer's data (e.g. no transcript clustering
// in a client); (c) best-effort diffs declared ownership against real code (who actually xadds/publishes
// each carrier). Cross-language, var-indirected writes are not always statically attributable, so (c)
// reports detected writers and hard-fails only on a clearly-attributable undeclared writer.
// GREEN-ON-EMPTY before shared/docs/calm/architecture.calm.json lands.
function gateDataflow() {
  const file = join(ROOT, "shared/docs/calm/architecture.calm.json");
  if (!existsSync(file)) { console.log("  ✓ gate:dataflow — no shared/docs/calm/architecture.calm.json yet (green-on-empty)"); return true; }
  let model; try { model = JSON.parse(readFileSync(file, "utf8")); }
  catch (e) { return fail([`dataflow: shared/docs/calm/architecture.calm.json is not valid JSON — ${e.message}`]); }

  const nodes = model.nodes || [], rels = model.relationships || [], flows = model.flows || [];
  const byId = new Map(nodes.map((n) => [n["unique-id"], n]));
  const relIds = new Set(rels.map((r) => r["unique-id"]));
  const errs = [];

  // (a0) seal — the chart is the asserted-true baseline; any change must be re-sealed (a deliberate,
  // reviewed act). Mirrors meetings/shared/checks/seals/contracts.json: `pnpm seal:arch` stamps the canonical hash; drift fails
  // here until re-sealed, so a silent edit to ownership/edges/flows can't slip through review.
  if (existsSync(ARCH_SEAL)) {
    const sealed = (JSON.parse(readFileSync(ARCH_SEAL, "utf8")) || {})["shared/docs/calm/architecture.calm.json"];
    if (sealed && sealed !== archHash()) errs.push("seal: shared/docs/calm/architecture.calm.json changed since last seal — review the diff, then run `pnpm seal:arch` (the chart is the asserted-true baseline; drift from it is deliberate-only)");
  }

  // (a) consistency: every relationship + flow transition references a declared node/relationship
  for (const r of rels) {
    const t = r["relationship-type"] || {}, refs = [];
    if (t.connects) refs.push(t.connects.source?.node, t.connects.destination?.node);
    for (const k of ["composed-of", "deployed-in"]) if (t[k]) { refs.push(t[k].container, ...(t[k].nodes || [])); }
    if (t.interacts) refs.push(...(t.interacts.nodes || []));
    for (const id of refs.filter(Boolean)) if (!byId.has(id)) errs.push(`relationship ${r["unique-id"]} -> unknown node '${id}'`);
  }
  for (const f of flows) for (const tr of (f.transitions || []))
    if (!relIds.has(tr["relationship-unique-id"])) errs.push(`flow ${f["unique-id"]} -> unknown relationship '${tr["relationship-unique-id"]}'`);

  // (a2) completeness — the model covers EVERY real service/module/contract/client (no drift), and no
  // node points at a path that no longer exists (no phantom). This is the anti-drift guard: add a module
  // without registering it here and CI goes red.
  // A name every walker skips (bytecode a pytest run leaves, a .venv, an *.egg-info) is not a module.
  const lsdirs = (p) => existsSync(join(ROOT, p)) ? readdirSync(join(ROOT, p)).filter((n) => { if (skippable(n)) return false; try { return statSync(join(ROOT, p, n)).isDirectory(); } catch { return false; } }) : [];
  const required = new Set();
  const modelPaths = new Set(nodes.flatMap((n) => (n.metadata || []).map((m) => m.path).filter(Boolean)));
  // meetings/<service>: each service folder is a node of its own, or its src/ is.
  for (const s of lsdirs("meetings")) {
    if (s === "shared" || s === "clients" || modelPaths.has(`meetings/${s}/src`)) continue;
    required.add(`meetings/${s}`);
  }
  for (const m of lsdirs("meetings/bot/modules")) required.add(`meetings/bot/modules/${m}`);
  if (lsdirs("meetings/gateway/tests").includes("conformance")) required.add("meetings/gateway/tests/conformance");
  for (const base of ["broker/contracts", "meetings/shared/contracts", "brain/shared/contracts"])
    for (const c of lsdirs(base)) if (/\.v\d+$/.test(c)) required.add(`${base}/${c}`);
  // a client that is composed-of (a "mapped" client) must register every src/* concern
  // module too, so its internal modularity can't drift either; unmapped clients stay opaque webclients.
  const containers = new Set(rels.filter((r) => r["relationship-type"]?.["composed-of"]).map((r) => r["relationship-type"]["composed-of"].container));
  for (const cl of lsdirs("clients")) {
    required.add(`clients/${cl}`);
    const clNode = nodes.find((n) => n["node-type"] === "webclient" && (n.metadata || []).some((mm) => mm.path === `clients/${cl}`));
    if (clNode && containers.has(clNode["unique-id"]))
      for (const d of lsdirs(`clients/${cl}/src`)) required.add(`clients/${cl}/src/${d}`);
  }
  for (const r of [...required].sort()) if (!modelPaths.has(r)) errs.push(`completeness: '${r}' exists on disk but is not registered in shared/docs/calm/architecture.calm.json`);
  for (const n of nodes) for (const m of (n.metadata || [])) if (m.path && !existsSync(join(ROOT, m.path)) && !(m.path.endsWith("/src") && packagesOf(dirname(m.path), ROOT).length)) errs.push(`completeness: node '${n["unique-id"]}' points at missing path '${m.path}'`);

  // path -> owning node (longest-prefix wins). EVERY path a node names counts, not only its first:
  // a service whose image is built from code outside its own directory names that code too, so its writes are attributed to it and not to
  // the domain around it.
  const paths = nodes.flatMap((n) => (n.metadata || []).filter((m) => m.path)
    .map((m) => ({ id: n["unique-id"], path: m.path })))
    .sort((a, b) => b.path.length - a.path.length);
  const ownerOf = (f) => (paths.find((p) => f.startsWith(p.path)) || {}).id;
  // Every source file is read once; each pattern below is matched against those lines.
  const OUTSIDE = /node_modules|\/dist\/|\.test\.|\/tests\/(?!conformance\/(?!.*\/?tests\/))|\/eval\//;
  const sources = sourceFiles(ROOT, ["clients", "meetings", "brain"]).filter((f) => /\.(py|ts|tsx)$/.test(f) && !OUTSIDE.test(f)).flatMap((f) => {
    try { return lstatSync(join(ROOT, f)).isFile() ? [[f, readFileSync(join(ROOT, f), "utf8")]] : []; } catch { return []; }
  });
  const grepFiles = (re) => { const r = new RegExp(re, "m"); return sources.filter(([, s]) => r.test(s)).map(([f]) => f); };

  // (b) render-only: a forbidden symbol must not be defined/used inside the node's own source.
  // Enforced with NO waiver — any render-only violation (reader re-deriving a producer's data) turns RED.
  for (const n of nodes) {
    const rc = (n.controls || {})["render-only"]; if (!rc) continue;
    const np = (n.metadata || []).find((m) => m.path)?.path;
    for (const req of (rc.requirements || [])) for (const sym of (req.config?.["forbidden-symbols"] || [])) {
      const hits = grepFiles(sym).filter((f) => !np || f.startsWith(np));
      if (!hits.length) continue;
      errs.push(`render-only: '${n["unique-id"]}' re-derives producer data — '${sym}' found in ${hits.map(rel).join(", ")}`);
    }
  }

  // (c) single-writer reality diff — best-effort, line-level (carrier name + write op on ONE line).
  // Var-indirected writes (e.g. `xadd(out_topic, …)`) and helper-built keys aren't statically
  // attributable, so this is REPORT-ONLY: it prints the detected ownership map and a soft note on any
  // literal undeclared writer, but never hard-fails (precise cross-language attribution is out of scope
  // for a static gate; (b) render-only is the enforcing check for reader re-derivation).
  // KEY-VALUE WRITES ARE SEEN TOO. A carrier that is a Redis key, hash or set — a revocation
  // record, a published credential, a recorded fault — is written with SET/HSET/SADD, and an op this
  // map did not name was grepped as its own literal, which finds nothing and reads as "no writer
  // to diff": green because unseen (ADR-0042). `kv-write` is any of the key-value writes, for a
  // carrier written with more than one of them.
  const opRe = {
    xadd: "x[aA]dd", publish: "publish", "db-write": "session\\.add|INSERT INTO|\\.insert\\(",
    set: "\\.set\\(", hset: "\\.hset\\(", sadd: "\\.sadd\\(",
    "kv-write": "\\.(set|hset|sadd|hdel|srem|delete|expire)\\(",
  };
  const lineHits = new Map();
  const grepLines = (re) => {
    if (!lineHits.has(re)) {
      const r = new RegExp(re), hits = [];
      for (const [f, s] of sources) if (r.test(s)) s.split("\n").forEach((l, i) => { if (r.test(l) && !OUTSIDE.test(l)) hits.push(`${f}:${i + 1}:${l}`); });
      lineHits.set(re, hits);
    }
    return lineHits.get(re);
  };
  const shared = [], report = [], undeclared = [];
  for (const n of nodes) {
    const own = (n.controls || {}).ownership; if (!own) continue;
    for (const req of (own.requirements || [])) {
      const { writers = [], match, op } = req.config || {}; if (!match) continue;
      // An op this gate cannot grep for is refused, not grepped as its own literal (ADR-0042).
      if (!opRe[op]) { errs.push(`carrier ${n["unique-id"]}: op '${op}' is not one gate:dataflow can see (${Object.keys(opRe).join(", ")})`); continue; }
      if (writers.length > 1) shared.push(`${n["unique-id"]}[${writers.join("+")}]`);
      const mre = new RegExp(match);
      const actual = new Set(grepLines(opRe[op])
        .filter((l) => mre.test(l.replace(/^[^:]*:\d+:/, "")))
        .map((l) => ownerOf(l.split(":")[0])).filter(Boolean));
      if (actual.size) report.push(`${n["unique-id"]}<-{${[...actual].join(",")}}`);
      for (const w of actual) if (!writers.includes(w)) undeclared.push(`${n["unique-id"]}<-${w} (declared [${writers.join(",")}])`);
    }
  }

  // (d) the concise DSL projection (shared/docs/views/architecture.dsl) must reflect the chart — it is GENERATED
  //     (shared/checks/tree/arch-dsl.mjs), never hand-edited, and is the always-in-context LLM view. A CALM edit that
  //     re-seals MUST regenerate it (`pnpm arch:dsl --write`) or this turns RED, so the projection never lies.
  try { execSync("node shared/checks/tree/arch-dsl.mjs --check", { cwd: ROOT, stdio: "pipe" }); }
  catch (e) { errs.push(`dsl: shared/docs/views/architecture.dsl is stale — run \`pnpm arch:dsl --write\` (generated from shared/docs/calm/architecture.calm.json, never hand-edited)`); }

  if (errs.length) return fail(["dataflow (P23) — data-flow ownership violations:", ...errs.map((e) => "   " + e)]);
  const carriers = nodes.filter((n) => (n.controls || {}).ownership).length;
  console.log(`  ✓ gate:dataflow — ${nodes.length} nodes · ${rels.length} edges · ${carriers} carriers · complete + sealed (P23)`);
  if (report.length) console.log(`     detected writers: ${report.join(" ")}`);
  if (shared.length) console.log(`     shared-writer (review, P23 prefers one): ${shared.join(" ")}`);
  if (undeclared.length) console.log(`     note (advisory, attribution approximate): ${undeclared.join("; ")}`);
  return true;
}

// gate:config-contract (ADR-0026) — the config.v1 deployment-config contract holds for every ADOPTED
// service (each entry of CONFIG_ADOPTED). Five checks per service:
//   1. its config.v1.json declaration conforms to the sealed schema (the contract's validate.mjs);
//   2. its vendored config_preflight.py is byte-identical to the canonical contract copy, or its
//      declared_settings.py uses the shared library's check, which says the same (library_copies.py);
//   3. declaration → surfaces: every declared key appears in each deploy surface its `targets` names
//      (compose: the service's `environment:` block;
//      helm: what the service's templates set, see helmTextKeys; lite: the supervisord program's
//      environment= line or an entrypoint.sh export);
//   4. surfaces → declaration: every key a surface sets on the service is declared (or carried in the
//      declaration's `surface_only` list with a reason) — only process-plumbing vars are allowlisted;
//   5. undeclared-read scan: every literal os.getenv/os.environ read in the service's source names a
//      declared key (so a new env read MUST land in the declaration — the SSOT — to pass CI);
//      the parts of the shared library that the service imports are its source too;
//   6. publish edges: a `publish-edge` key names the carriers it hands over (class `publish-edge`,
//      field `publishes_events`), and each must be registered in the flows carrier census OWNED BY
//      THIS SERVICE'S DOMAIN. A PUBLISH EDGE IS NOT A DEPENDENCY — a dependency is a call whose
//      answer the caller needs, a publish is a fact handed over best-effort and swallowed — and
//      without this check the sanctioned way for two domains to couple has no declaration that
//      says so: the only classes available all mean "this service needs this value", so declaring
//      a publish target as one of them would assert the publisher depends on the consumer, which
//      is the one thing it must not do. The census makes `publishes_events` load-bearing rather
//      than a comment: one producing domain per carrier, checkable.
//   7. .env.example: every name in it is read by the compose file or by a Makefile or script of the deployment,
//      so an operator is never offered a setting that reaches nothing.
const CONFIG_CONTRACT_DIR = join(ROOT, "meetings", "shared", "contracts", "config.v1");
// process-plumbing vars a surface may set without a declaration entry (kept TIGHT + documented):
// interpreter/runtime wiring only, never product config.
// An entry here is a hole in the SSOT, so it earns its place by a surface that actually sets it and
// a service that actually reads it.
const CONFIG_SURFACE_ALLOW = new Set(["PYTHONUNBUFFERED", "PYTHONPATH", "DISPLAY", "NODE_ENV", "HOSTNAME", "TZ", "PGTZ"]);
// Chart plumbing the Helm reader sees once it follows `include` into _helpers.tpl, set on EVERY
// component by a shared helper and consumed by the process or by Kubernetes itself, never read as
// product config: `vexa.extraCA.env` points each runtime's trust store at the operator's CA bundle,
// and `vexa.redisPasswordEnv` is the `$(REDIS_PASSWORD)` source Kubernetes expands into REDIS_URL.
// Held for the helm surface only (check 4); a service that READS one still has to declare it.
const HELM_PLUMBING_ALLOW = new Set(["SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO", "NODE_EXTRA_CA_CERTS", "VEXA_EXTRA_CA_FILE", "AWS_CA_BUNDLE", "REDIS_PASSWORD"]);
// literal env-read spellings the scanner recognizes (Python; `_os` aliases included by substring match)
const CONFIG_READ_RES = [
  /os\.getenv\(\s*["']([A-Z][A-Z0-9_]*)["']/g,
  /os\.environ\.get\(\s*["']([A-Z][A-Z0-9_]*)["']/g,
  /os\.environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]/g,
  /os\.environ\.setdefault\(\s*["']([A-Z][A-Z0-9_]*)["']/g,
];
// The flows carrier census — the registry a publish edge's `publishes_events` is checked against.
// GREEN-ON-EMPTY: no census yet ⇒ publish edges are still declared and still schema-checked, they
// are simply not cross-referenced (the same rule every other gate here follows).
const CARRIER_CENSUS = join(ROOT, "meetings", "shared", "contracts", "flows.v1", "carriers.json");
function carrierOwners() {
  if (!existsSync(CARRIER_CENSUS)) return null;
  const owners = new Map();
  for (const c of JSON.parse(readFileSync(CARRIER_CENSUS, "utf8")).carriers || []) owners.set(c.event, c.owner);
  return owners;
}
// A service's DOMAIN is the tree it lives in: `meetings/identity/…` → identity.
// Derived rather than tabulated: a second table of which service is which domain is a second place
// the answer lives, and the path already says it. The meeting services proper are one domain.
const MEETING_SERVICES = new Set(["meeting-api", "bot", "desktop", "transcription"]);
const serviceDomain = (declPath) => {
  const [top, name] = declPath.split("/");
  return top === "meetings" && MEETING_SERVICES.has(name) ? "meetings" : name;
};

// A service of meetings: its declaration, its source, and how it checks the one against the other: a
// copy of the contract's preflight, or a module beside the declaration (`declared_settings.py`) that
// hands it to the shared library's check.
function pythonService(folder, pkg) {
  const decl = whereIs(`${folder}/src/${pkg}/config.v1.json`, ROOT);
  const copy = join(dirname(decl), "config_preflight.py");
  const beside = existsSync(join(ROOT, dirname(decl))) ? readdirSync(join(ROOT, dirname(decl))).filter((n) => n.endsWith(".py")) : [];
  const usesShared = !existsSync(join(ROOT, copy)) && beside.map((n) => readFileSync(join(ROOT, dirname(decl), n), "utf8")).some((text) =>
    /^from vexa_shared\.settings_check import .*\bSettingsCheck\b/m.test(text) &&
    /SettingsCheck\(\s*Path\(__file__\)\.with_name\("config\.v1\.json"\)/.test(text));
  // The copy may already carry the module's new name.
  const renamed = join(dirname(decl), "declared_settings.py");
  const own = !existsSync(join(ROOT, copy)) && existsSync(join(ROOT, renamed)) ? renamed : copy;
  return { decl, preflight: usesShared ? null : own, scan: sourceOf(folder, ROOT) };
}

const CONFIG_ADOPTED = [
  {
    service: "meeting-api",
    ...pythonService("meetings/meeting-api", "meeting_api"),
    compose: "meeting-api", helm: ["meeting-api/deployment.yaml"], lite: "meeting-api",
  },
  {
    service: "runtime",
    ...pythonService("meetings/runtime", "vexa_runtime"),
    compose: "runtime", helm: ["runtime/deployment.yaml"], lite: "runtime",
  },
  // Deployed on its own (meetings/transcription/deploy), so it is on none of the three surfaces.
  ...(existsSync(join(ROOT, "meetings/transcription/vexa_transcription/config.v1.json")) ? [{
    service: "transcription",
    ...pythonService("meetings/transcription", "transcription"),
    compose: [], helm: [], lite: null,
  }] : []),
  {
    // Deployed on its own (meetings/transcription/deploy), so it is on none of the three surfaces.
    service: "transcription",
    decl: "meetings/transcription/vexa_transcription/config.v1.json",
    preflight: null,
    scan: ["meetings/transcription/vexa_transcription"],
    compose: [], helm: [], lite: null,
  },
  {
    // #526: the two services carrying today's fail-closed INTERNAL_API_SECRET guard.
    service: "admin-api",
    ...pythonService("meetings/identity", "admin_api"),
    compose: "admin-api", helm: ["identity/deployment.yaml"], lite: "admin-api",
  },
  {
    // the MCP surface a person's own agent connects to, and (ADR-0037) the ONE
    // MCP server the gateway relays /mcp to. Adopted late: it shipped
    // with ELEVEN env keys and no declaration and no preflight, so the one service whose whole job
    // is to be the product's front door was the one service nothing checked. Deployed on every
    // surface now — compose, the chart's mcp/deployment.yaml and lite's [program:mcp].
    service: "mcp",
    ...pythonService("meetings/clients/mcp", "vexa_mcp"),
    compose: "mcp", helm: ["mcp/deployment.yaml"], lite: "mcp",
  },
  {
    service: "gateway",
    ...pythonService("meetings/gateway", "gateway"),
    compose: "gateway", helm: ["gateway/deployment.yaml"], lite: "gateway",
  },
  {
    // The credential broker (ADR-0040), here as the store of bot accounts; the brain's own surfaces are checked in brain/. lite is null on purpose: Lite runs
    // everything as root in one container, so no process boundary could keep the human key from a bot.
    service: "credential-broker",
    decl: "broker/vexa_broker/config.v1.json",
    preflight: "broker/vexa_broker/config_preflight.py",
    scan: ["broker/vexa_broker"],
    compose: "credential-broker", helm: ["deployment-credential-broker.yaml"], lite: null,
  },
  {
    // THE DASHBOARD, ADOPTED BY FAMILY. It is TypeScript, so there is no vendored Python preflight to
    // compare and its reads are scanned as `process.env.KEY`. Checks 4 and 5 hold the key families
    // named in `families`: what the start needs, the sign-in mail, the Microsoft provider and who may register. Widening the
    // adoption is adding a family here and its keys to the declaration.
    service: "dashboard",
    decl: "meetings/clients/dashboard/config.v1.json",
    preflight: null,
    scan: [], scanTs: ["meetings/clients/dashboard/src"],
    families: ["VEXA_API_URL", "VEXA_ADMIN_API_", "NEXTAUTH_SECRET", "JWT_SECRET", "SMTP_", "AZURE_AD_", "ALLOW_REGISTRATIONS"],
    compose: "dashboard", helm: ["dashboard/deployment.yaml"], lite: "dashboard",
  },
];

// TypeScript env reads (the dashboard): `process.env.KEY` and `process.env["KEY"]`.
const CONFIG_READ_RES_TS = [
  /process\.env\.([A-Z][A-Z0-9_]*)/g,
  /process\.env\[\s*["'`]([A-Z][A-Z0-9_]*)["'`]\s*\]/g,
];
function scanTsEnvReads(paths) {
  const found = new Map();
  const visit = (p) => {
    let st; try { st = statSync(p); } catch { return; }
    if (st.isDirectory()) {
      for (const name of readdirSync(p)) {
        if (skippable(name) || name === "__tests__") continue;
        visit(join(p, name));
      }
      return;
    }
    const name = p.split("/").pop();
    if (!/\.(ts|tsx|mjs|js)$/.test(name) || /\.(test|spec)\.[cm]?[jt]sx?$/.test(name)) return;
    const text = readFileSync(p, "utf8");
    for (const re of CONFIG_READ_RES_TS) {
      re.lastIndex = 0;
      for (const m of text.matchAll(re)) if (!found.has(m[1])) found.set(m[1], rel(p));
    }
  };
  for (const d of paths) if (existsSync(join(ROOT, d))) visit(join(ROOT, d));
  return found;
}

// docker-compose.yml is parsed line-wise (no YAML dep): a service block runs from `  name:` to the
// next 2-space key; its `environment:` list items are `- KEY=…`, or `- KEY` alone, which passes the .env's value on when there
// is one.
function composeServiceEnv(service) {
  const text = readFileSync(join(ROOT, "meetings", "shared", "deploy", "compose", "docker-compose.yml"), "utf8");
  const lines = text.split("\n");
  const start = lines.findIndex((l) => l.trimEnd() === `  ${service}:`);
  if (start < 0) return null;
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i++) {
    if (/^  [A-Za-z0-9_-]+:\s*$/.test(lines[i].trimEnd())) { end = i; break; }
  }
  const block = lines.slice(start, end);
  const keys = new Set();
  // `- KEY=` with nothing after it keeps a key of the .env away from the service: it is `withheld`, not set.
  const withheld = new Set();
  let inEnvironment = false;                       // `- KEY` alone is a capability in cap_add
  for (const l of block) {
    if (/^    [a-z_]+:/.test(l)) inEnvironment = l.trim() === "environment:";
    const m = l.match(/^\s*-\s*([A-Z][A-Z0-9_]*)=(.*)$/);
    if (m) { keys.add(m[1]); if (!m[2].trim()) withheld.add(m[1]); }
    const passed = inEnvironment && l.match(/^\s*-\s*([A-Z][A-Z0-9_]*)\s*$/);
    if (passed) keys.add(passed[1]);
  }
  return { keys, withheld };
}
// The names .env.example offers, commented examples included, that nothing in the deployment reads.
function dotEnvExampleUnread() {
  const deploy = join(ROOT, "meetings", "shared", "deploy");
  const example = readFileSync(join(deploy, "compose", ".env.example"), "utf8");
  const offered = new Set([...example.matchAll(/^#?([A-Z][A-Z0-9_]*)=/gm)].map((m) => m[1]));
  const code = (f) => readFileSync(join(deploy, f), "utf8").replace(/^\s*#.*$/gm, "");
  const compose = code(join("compose", "docker-compose.yml"));
  const read = new Set([...compose.matchAll(/\$\{([A-Z][A-Z0-9_]*)|^\s*-\s*([A-Z][A-Z0-9_]*)\s*$/gm)].map((m) => m[1] || m[2]));
  for (const f of readdirSync(deploy, { recursive: true }))
    if (/(^|\/)Makefile$|\.sh$/.test(f) && !/(^|\/)(tests|node_modules)\//.test(f))
      for (const m of code(f).matchAll(/\b[A-Z][A-Z0-9_]*\b/g)) read.add(m[0]);
  return [...offered].filter((k) => !read.has(k));
}
// A Helm template sets a key on its containers in four spellings, and the reader takes all four:
//   `- name: KEY`              an env entry;
//   `  KEY: …`                 a key of a rendered Secret's/ConfigMap's stringData/data (envFrom);
//   `export KEY=…`             a container's shell wrapper composing a value from other env;
//   `include "vexa.<helper>"`  a named template, read the same way (recursively), because its body
//                              is where those lines land once the chart renders.
// Template comments ({{/* … */}}) and YAML comment lines are not read: prose naming a key sets nothing.
const HELM_TEMPLATES = join(ROOT, "meetings", "shared", "deploy", "helm", "charts", "vexa", "templates");
const helmUncomment = (text) => text.replace(/\{\{-?\s*\/\*[\s\S]*?\*\/\s*-?\}\}/g, "").replace(/^\s*#.*$/gm, "");
let helmDefines = null;
function helmDefine(name) {
  if (!helmDefines) {
    helmDefines = new Map();
    for (const f of readdirSync(HELM_TEMPLATES, { recursive: true }).filter((n) => n.endsWith(".tpl"))) {
      // a define's body runs to the next define in the file (comments between them are stripped)
      const parts = helmUncomment(readFileSync(join(HELM_TEMPLATES, f), "utf8")).split(/\{\{-?\s*define\s+"/);
      for (const p of parts.slice(1)) helmDefines.set(p.slice(0, p.indexOf('"')), p.slice(p.indexOf('"') + 1));
    }
  }
  return helmDefines.get(name);
}
function helmTextKeys(text, keys, seen) {
  for (const m of text.matchAll(/-\s+name:\s+([A-Z][A-Z0-9_]*)\b/g)) keys.add(m[1]);
  for (const m of text.matchAll(/(?:^|[\s;&|])export\s+([A-Z][A-Z0-9_]*)=/gm)) keys.add(m[1]);
  // a stringData/data map runs from its column-0 key to the next column-0 line
  for (const m of text.matchAll(/^(?:stringData|data):[ \t]*\n((?:[ \t]+.*\n|[ \t]*\n)*)/gm))
    for (const k of m[1].matchAll(/^ {2}([A-Z][A-Z0-9_]*):/gm)) keys.add(k[1]);
  for (const m of text.matchAll(/include\s+"(vexa\.[A-Za-z0-9_.]+)"/g)) {
    if (seen.has(m[1])) continue;
    seen.add(m[1]);
    const body = helmDefine(m[1]);
    if (body) helmTextKeys(body, keys, seen);
  }
}
function helmEnvKeys(templates) {
  const keys = new Set();
  for (const t of templates) helmTextKeys(helmUncomment(readFileSync(join(HELM_TEMPLATES, t), "utf8")), keys, new Set());
  return keys;
}
function liteProgramEnv(program) {
  const text = readFileSync(join(ROOT, "meetings", "shared", "deploy", "lite", "supervisord.conf"), "utf8");
  const m = text.split(new RegExp(`\\[program:${program}\\]`))[1];
  if (!m) return new Set();
  const section = m.split(/\n\[/)[0];
  const envLine = (section.match(/^environment=(.*)$/m) || [])[1] || "";
  return new Set([...envLine.matchAll(/([A-Z][A-Z0-9_]*)=/g)].map((x) => x[1]));
}
// key -> "file:line" of the export, in entrypoint.sh and the steps of the start it runs (boot/*.sh). A Map, not a Set, so check 6 can name the place;
// `.has()` keeps it a drop-in for check 3's fallback use. An `export` is read wherever it stands as a
// shell word — indented inside an `if` or a `{ … }` group, after a `case` label on the same line,
// after `;`, `&&` or `||` — not only at column 0: a setting the entrypoint exports from a branch
// reaches every program all the same. Comment lines are skipped.
const LITE_EXPORT_RE = /(?:^|[\s;&|()])export\s+([A-Z][A-Z0-9_]*)=/g;
const liteEntrypointExports = () => {
  const lite = join(ROOT, "meetings", "shared", "deploy", "lite");
  const steps = readdirSync(join(lite, "boot")).filter((n) => n.endsWith(".sh")).sort().map((n) => `boot/${n}`);
  const out = new Map();
  for (const f of ["entrypoint.sh", ...steps]) {
    const lines = readFileSync(join(lite, f), "utf8").split("\n");
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].trimStart().startsWith("#")) continue;
      for (const m of lines[i].matchAll(LITE_EXPORT_RE)) if (!out.has(m[1])) out.set(m[1], `${f}:${i + 1}`);
    }
  }
  return out;
};
// The keys Lite's entrypoint (entrypoint.sh and boot/*.sh) exports that NO config.v1-adopted service declares,
// each naming the program it belongs to. entrypoint.sh is a SHARED surface: its exports land in the
// environment every supervisord program inherits, so a key cannot be attributed to one service the
// way a compose `environment:` block or a helm template can. The list is therefore the honest
// alternative to attributing them wrongly — and, like `surface_only`, it is a backlog: an entry
// leaves when its program adopts config.v1. Kept TIGHT: a key belonging to an ADOPTED service must
// be declared, never listed here.
const CONFIG_LITE_UNADOPTED = {
  VEXA_PUBLIC_API_URL: "meetings/clients/dashboard — the browser-visible API base; not in the dashboard's adopted families",
  DASHBOARD_PUBLIC_URL: "meetings/clients/dashboard — its own public origin (NEXTAUTH_URL); same",
  VEXA_API_KEY: "the lite bootstrap's own key for the smoke calls it makes at start-up; belongs to no service's declaration",
  REDIS_PASSWORD: "the internal valkey's default-user password ([program:redis] --requirepass); the services receive it inside REDIS_URL, and no adopted service reads it by this name",
  VEXA_LITE_STATE_DIR: "the Lite entrypoint's own state directory (the persisted NEXTAUTH_SECRET and the gateway-identity.v1 keypair); supervisord interpolates it into the gateway's signing-key path and the verifiers' public-key path, and no service reads it",
  REDIS_HOST: "the Lite entrypoint's own part of the internal REDIS_URL it composes (an operator may point it elsewhere); every service receives REDIS_URL, and none reads this",
  REDIS_PORT: "the same, the port part of the internal REDIS_URL; no service reads it",
  ADMIN_API_HOST: "the Lite entrypoint's bind address for [program:admin-api] (supervisord interpolates it into that program's HOST); admin-api reads HOST, not this name",
};
function scanEnvReads(dirs, spellings = CONFIG_READ_RES) {
  const found = new Map(); // key -> first "file" it was seen in
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      if (skippable(name) || name === "tests") continue;
      const p = join(dir, name);
      let s; try { s = statSync(p); } catch { continue; }
      if (s.isDirectory()) { walk(p); continue; }
      if (!name.endsWith(".py")) continue;
      const text = readFileSync(p, "utf8");
      for (const re of spellings) {
        re.lastIndex = 0;
        for (const m of text.matchAll(re)) {
          if (!found.has(m[1])) found.set(m[1], rel(p));
        }
      }
    }
  };
  for (const d of dirs) if (existsSync(join(ROOT, d))) walk(join(ROOT, d));
  return found;
}

// The parts of the shared library a service's source imports, and the parts those import: a setting that a
// part reads by its name is a setting of every service that uses it.
const LIBRARY = "meetings/shared/library/vexa_shared";
// The library is handed the environment, so it can also name a setting on what it was handed.
const LIBRARY_READ_RES = [...CONFIG_READ_RES,
  /\benv\.get\(\s*["']([A-Z][A-Z0-9_]*)["']/g,
  /\benv\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]/g,
  /\bvalues\.text\(\s*env\s*,\s*["']([A-Z][A-Z0-9_]*)["']/g,
];
function libraryPartsOf(dirs) {
  const parts = new Set();
  const visit = (dir) => {
    for (const name of readdirSync(join(ROOT, dir))) {
      if (skippable(name) || name === "tests") continue;
      const path = `${dir}/${name}`;
      if (statSync(join(ROOT, path)).isDirectory()) { visit(path); continue; }
      if (!name.endsWith(".py")) continue;
      const text = readFileSync(join(ROOT, path), "utf8");
      const named = [...text.matchAll(/^\s*(?:from|import) vexa_shared\.(\w+)/gm)].map((m) => m[1]);
      for (const m of text.matchAll(/^\s*from vexa_shared import (?:\(([^)]*)\)|(.*))/gm)) named.push(...(m[1] ?? m[2]).match(/\w+/g) ?? []);
      for (const part of named) {
        const folder = `${LIBRARY}/${part}`;
        if (parts.has(folder) || !existsSync(join(ROOT, folder))) continue;
        parts.add(folder);
        visit(folder);
      }
    }
  };
  for (const dir of dirs) if (existsSync(join(ROOT, dir))) visit(dir);
  return [...parts];
}

function gateConfigContract() {
  if (!existsSync(CONFIG_CONTRACT_DIR)) { console.log("  ✓ gate:config-contract — no config.v1 contract yet (green-on-empty)"); return true; }
  const canonical = readFileSync(join(CONFIG_CONTRACT_DIR, "preflight.py"), "utf8");
  const entrypointExports = liteEntrypointExports();
  const errs = dotEnvExampleUnread().map((k) => `.env.example offers ${k}, which neither compose nor a Makefile or script reads — drop it, or wire it`);
  if (existsSync(join(ROOT, "meetings", "shared", "library"))) {
    const copies = spawnSync("python3", [join(HERE, "tree", "library_copies.py"), ROOT], { encoding: "utf8" });
    if (copies.status !== 0) errs.push(...(copies.stdout || copies.stderr || String(copies.error)).trim().split("\n"));
  }
  const owners = carrierOwners();
  const edgeCarriers = new Set();
  let keyCount = 0, capCount = 0, edgeCount = 0;
  const present = CONFIG_ADOPTED.map((s) => join(ROOT, s.decl)).filter((f) => existsSync(f));
  const conforms = new Map(runChecks(present.map((f) => ({ script: join(CONFIG_CONTRACT_DIR, "validate.mjs"), args: ["--check", "--file", f] })))
    .map((r, i) => [present[i], r]));
  for (const svc of CONFIG_ADOPTED) {
    const declPath = join(ROOT, svc.decl);
    if (!existsSync(declPath)) { errs.push(`${svc.service}: declaration missing (${svc.decl})`); continue; }
    // 1. schema conformance (the contract's own validator — same oracle as gate:schema)
    if (conforms.get(declPath).code !== 0) { errs.push(`${svc.service}: declaration does not conform:\n${conforms.get(declPath).out.slice(-800)}`); continue; }
    // 2. the vendored preflight is the canonical one, byte for byte (a TypeScript service has none)
    if (svc.preflight !== null && (!existsSync(join(ROOT, svc.preflight)) || readFileSync(join(ROOT, svc.preflight), "utf8") !== canonical))
      errs.push(`${svc.service}: ${svc.preflight} is missing or has drifted from meetings/shared/contracts/config.v1/preflight.py (vendor it VERBATIM)`);
    const decl = JSON.parse(readFileSync(declPath, "utf8"));
    const declared = new Set((decl.keys || []).map((k) => k.key));
    const surfaceOnly = new Set((decl.surface_only || []).map((k) => k.key));
    keyCount += declared.size; capCount += Object.keys(decl.capabilities || {}).length;
    // A service whose processes are separate compose lanes names them all (an array); their
    // environments are read as one surface.
    const lanes = [].concat(svc.compose);
    const laneEnvs = lanes.map((l) => [l, composeServiceEnv(l)]);
    const missingLane = laneEnvs.find(([, env]) => !env);
    if (missingLane) { errs.push(`${svc.service}: compose service '${missingLane[0]}' not found`); continue; }
    const compose = {
      keys: new Set(laneEnvs.flatMap(([, env]) => [...env.keys])),
    };
    const helm = helmEnvKeys(svc.helm);
    // A service that is not on a surface yet declares no keys for it (`targets: []`); an
    // absent program name means that surface simply contributes nothing to check 4.
    const lite = svc.lite ? liteProgramEnv(svc.lite) : new Set();
    // 3. declaration → surfaces (per the key's declared targets; default = all three)
    for (const k of decl.keys || []) {
      const targets = k.targets ?? ["compose", "helm", "lite"];
      if (targets.includes("compose") && !compose.keys.has(k.key))
        errs.push(`${svc.service}: ${k.key} declared for compose but absent from the '${lanes.join("'/'")}' environment block`);
      if (targets.includes("helm") && !helm.has(k.key))
        errs.push(`${svc.service}: ${k.key} declared for helm but absent from ${svc.helm.join("/")}`);
      if (targets.includes("lite") && !lite.has(k.key) && !entrypointExports.has(k.key))
        errs.push(`${svc.service}: ${k.key} declared for lite but absent from [program:${svc.lite}] env and entrypoint.sh exports`);
    }
    // 4. surfaces → declaration (explicit entries only).
    //    A service adopted by family is held to its families only.
    const inScope = (key) => !svc.families || svc.families.some((f) => key.startsWith(f));
    const given = new Set(laneEnvs.flatMap(([, env]) => [...env.keys].filter((k) => !env.withheld.has(k))));
    const surfaceSets = [["compose", given], ["helm", helm], ["lite", lite]];
    for (const [surface, keys] of surfaceSets) {
      for (const key of keys) {
        if (surface === "helm" && HELM_PLUMBING_ALLOW.has(key)) continue;
        if (inScope(key) && !declared.has(key) && !surfaceOnly.has(key) && !CONFIG_SURFACE_ALLOW.has(key))
          errs.push(`${svc.service}: ${surface} sets ${key} but the declaration does not carry it (declare it, or list it in surface_only with a reason)`);
      }
    }
    // 5. undeclared literal env reads in the service's source (Python, and TypeScript for the dashboard)
    const reads = new Map([...scanEnvReads(libraryPartsOf(svc.scan), LIBRARY_READ_RES), ...scanEnvReads(svc.scan), ...(svc.scanTs ? scanTsEnvReads(svc.scanTs) : [])]);
    for (const [key, where] of reads) {
      if (inScope(key) && !declared.has(key) && !CONFIG_SURFACE_ALLOW.has(key))
        errs.push(`${svc.service}: undeclared env read ${key} at ${where} — add it to ${svc.decl}`);
    }
    // 6. publish edges → the carrier census (one producing domain per carrier)
    const domain = serviceDomain(svc.decl);
    for (const k of (decl.keys || []).filter((x) => x.class === "publish-edge")) {
      edgeCount++;
      for (const ev of k.publishes_events || []) {
        edgeCarriers.add(ev);
        if (!owners) continue;                       // green-on-empty: no census to check against
        if (!owners.has(ev)) {
          errs.push(`${svc.service}: ${k.key} publishes ${ev}, which is in no carrier census — register it in ${rel(CARRIER_CENSUS)} (owner, refs, cardinality), or stop publishing it`);
        } else if (owners.get(ev) !== domain) {
          errs.push(`${svc.service}: ${k.key} publishes ${ev}, but the census records it as owned by '${owners.get(ev)}' and this service is '${domain}' — a carrier has exactly ONE producing domain, and a second producer is how a consumer that must act once acts twice`);
        }
      }
    }
  }
  // 6. the shared lite entrypoint, surface → declaration. Checks 3 and 4 walk compose, helm
  //    and the supervisord program env in BOTH directions — but entrypoint.sh was read only in the
  //    declaration→surface direction (as check 3's fallback), so it was the one surface, in the one
  //    direction, that nothing walked: a key DELETED from a declaration while the entrypoint still
  //    exported it left no refusal and no warning, and the operator kept setting a value that
  //    reached nothing. Attribution is by construction impossible here (see CONFIG_LITE_UNADOPTED),
  //    so the rule is: SOME adopted service declares it, or it is listed with the program it serves.
  const declaredAnywhere = new Set();
  const secrecy = new Map();   // key -> Map(secret flag -> [service])
  for (const svc of CONFIG_ADOPTED) {
    const declPath = join(ROOT, svc.decl);
    if (!existsSync(declPath)) continue;
    const decl = JSON.parse(readFileSync(declPath, "utf8"));
    for (const k of decl.keys || []) {
      declaredAnywhere.add(k.key);
      if (!secrecy.has(k.key)) secrecy.set(k.key, new Map());
      const flag = k.secret === true;
      secrecy.get(k.key).set(flag, [...(secrecy.get(k.key).get(flag) || []), svc.service]);
    }
    for (const k of decl.surface_only || []) declaredAnywhere.add(k.key);
  }
  // 6. ONE KEY, ONE SECRECY. A setting declared by two services is one
  //    value an operator sets once; if one declaration calls it a secret and the other does not, one
  //    service's docs and logs treat it as a credential and the other's print it.
  for (const [key, flags] of secrecy) if (flags.size > 1)
    errs.push(`${key}: declared secret by ${flags.get(true).join(", ")} and not by ${flags.get(false).join(", ")} — one setting, one "secret" flag`);
  for (const [key, where] of entrypointExports) {
    if (declaredAnywhere.has(key) || CONFIG_SURFACE_ALLOW.has(key) || key in CONFIG_LITE_UNADOPTED) continue;
    errs.push(`lite: meetings/shared/deploy/lite/${where} exports ${key} but no adopted service's config.v1 declares it — declare it on the service that reads it, or list it in CONFIG_LITE_UNADOPTED (shared/checks/gates.mjs) naming the program it serves`);
  }

  if (errs.length) return fail(["config-contract (ADR-0026) — config.v1 violations:", ...errs.map((e) => "   " + e)]);
  const edges = edgeCount
    ? ` · ${edgeCount} publish edge key(s) carrying ${edgeCarriers.size} carrier(s)${owners ? "" : " (no census — uncrossed)"}`
    : " · no publish edge declared";
  console.log(`  ✓ gate:config-contract — ${CONFIG_ADOPTED.length} adopted service(s) · ${keyCount} declared keys · ${capCount} capabilities${edges} · ${entrypointExports.size} lite entrypoint export(s) · declarations ≡ deploy surfaces ≡ code reads (both directions, every surface)`);
  return true;
}

// gate:db-schema (#db-seal) — the DB schema is FROZEN in meetings/shared/checks/seals/schema.json. Any table, column,
// index or constraint add, drop, or change (in identity's models, meeting-api's mirror or the broker's SQLite) trips this gate and requires a
// deliberate `pnpm seal:schema` re-seal — a human review step. This is the structural enforcement of
// "no unreviewed database changes": a stray migration or model edit can no longer land silently.
function _schemaDigest() {
  return JSON.parse(execSync("python3 shared/checks/tree/schema_digest.py", { cwd: ROOT }).toString());
}

function _flattenSchema(d) {
  const flat = {};
  for (const [file, tables] of Object.entries(d)) {
    const svc = _serviceOf(file) || file;
    for (const [t, cols] of Object.entries(tables))
      for (const [c, def] of Object.entries(cols)) flat[`${svc}::${t}.${c}`] = def;
  }
  return flat;
}

function gateDbSchema() {
  if (!existsSync(SCHEMA_SEAL)) return fail(["gate:db-schema — meetings/shared/checks/seals/schema.json missing (run `pnpm seal:schema` to freeze the current DB schema)"]);
  let current;
  try { current = _schemaDigest(); }
  catch (e) { return fail([`gate:db-schema — could not compute the schema digest (python3 shared/checks/tree/schema_digest.py):\n${errText(e).slice(-600)}`]); }
  const cur = _flattenSchema(current);
  const old = _flattenSchema(JSON.parse(readFileSync(SCHEMA_SEAL, "utf8")));
  const errs = [];
  for (const k of Object.keys(cur)) if (!(k in old)) errs.push(`ADDED    ${k} = ${cur[k]}`);
  for (const k of Object.keys(old)) if (!(k in cur)) errs.push(`REMOVED  ${k}`);
  for (const k of Object.keys(cur)) if (k in old && cur[k] !== old[k]) errs.push(`CHANGED  ${k}: ${old[k]}  →  ${cur[k]}`);
  if (errs.length) return fail([
    "db-schema — the DB schema drifted from meetings/shared/checks/seals/schema.json. A deliberate change needs `pnpm seal:schema` + human review:",
    ...errs.map((e) => "   " + e),
  ]);
  const tables = new Set(Object.keys(cur).map((k) => k.split(".")[0]));
  const extra = Object.keys(cur).filter((k) => k.split(".").pop().startsWith("__")).length;
  console.log(`  ✓ gate:db-schema — ${Object.keys(cur).length - extra} columns and ${extra} index and constraint entries across ${tables.size} sealed table(s) match meetings/shared/checks/seals/schema.json`);
  return true;
}

// gate:db-budget (#529) — the connection-budget accounting the 2026-04-21 outage lacked. Every
// service that constructs a Postgres engine must be in meetings/shared/deploy/db-budget.json; Σ(helm replicas ×
// per-service pool ceiling) + reserved must fit max_connections; and no service's code may set a
// pool_size/max_overflow HIGHER than its declared ceiling (so the budget can't silently under-count).
// Both scans below read the COMMITTED tree via `git grep --untracked` — tracked files plus new
// not-yet-added ones, never gitignored paths. The .venv/site-packages trees gate:python materializes
// under the services match both patterns (numpy fixtures set pool_size=; sqlalchemy defines
// create_async_engine) and must not enter the budget. --untracked keeps a brand-new .py in scope.
//
// Both scans count a service's PRODUCTION source only. A test's engine is a throwaway no deployment
// runs: it holds zero production connections, so a pool literal in a test cannot under-state a budget
// whose unit is Σ(helm replicas × pool ceiling), and counting one could only invent a red against a
// service whose deployed pool is whatever its production source says. Excluding tests is therefore
// the contract gateDbBudget() already states in its own error text ("no non-test source constructs a
// DB engine there") — the two scans share one path test so they can never disagree on the population.
//
// A file is a test when it sits under a tests/ dir or its BASENAME starts with test_ — not merely
// when "test_" occurs somewhere in the path, which would drop production files (latest_pool.py) out
// of a production budget: the one direction this gate must never fail. pytest's other convention,
// the *_test.py suffix, is deliberately NOT a rule: production source may carry it (a module that
// implements a "test this setting" button), and excluding it would under-count.
const _isTestPath = (p) => /(^|\/)tests?\//.test(p) || /(^|\/)test_[^/]*$/.test(p);

// The service a file belongs to: `core/<domain>/services/<name>/…` or `meetings/<name>/…`. The identity
// service is deployed, and budgeted, as admin-api.
function _serviceOf(path) {
  // The tables both services know, when the seal names the library's file: they are meeting-api's.
  if (path.startsWith("meetings/shared/library/vexa_shared/meeting_tables/")) return "meeting-api";
  const m = path.match(/\/services\/([^/]+)\//) || path.match(/^meetings\/(?!shared\/|clients\/)([^/]+)\//);
  return m && (m[1] === "identity" ? "admin-api" : m[1]);
}

function _dbHoldingServices() {
  let out;
  try {
    out = execSync("git grep --untracked -lE 'create_async_engine|pg8000\\.dbapi\\.connect' -- 'core/*.py' 'meetings/*.py' 'brain/*.py'", { cwd: ROOT }).toString();
  } catch { return new Set(); }  // grep exit 1 = no matches
  const svcs = new Set();
  for (const path of out.split("\n")) {
    if (!path || _isTestPath(path)) continue;
    const svc = _serviceOf(path);
    if (svc) svcs.add(svc);
  }
  return svcs;
}

// One pool setting: a literal (pool_size=1), or the default of the setting that carries it
// (settings.integer("DB_POOL_SIZE", 5), either quote, the default by position or by name).
const POOL_SET = /(pool_size|max_overflow) *= *(\d+)|\.integer\( *["']DB_(POOL_SIZE|MAX_OVERFLOW)["'] *, *(?:default *= *)?(\d+)/g;
const POOL_GREP = `(pool_size|max_overflow) *= *[0-9]+|\\.integer\\( *["']DB_(POOL_SIZE|MAX_OVERFLOW)["'] *, *(default *= *)?[0-9]+`;

function _explicitPool() {
  // The largest pool_size / max_overflow each service's production code sets, and where, keyed by
  // _serviceOf; a file that belongs to no one service (the shared library) is keyed "*" and counts for
  // every service. A setting's default is what a pod without an override runs. Used to reject an
  // under-stated budget. `-n`, never `-h`: the path has to survive the scan both to be filtered on and
  // to name the file in the error — a bare number is a verdict nobody can trace back to a line. Every
  // setting on a line is read, so neither of two hides behind the other; a line that is a comment is not.
  let out = "";
  try {
    out = execFileSync("git", ["grep", "--untracked", "-nE", POOL_GREP, "--", "core/*.py", "meetings/*.py", "brain/*.py"], { cwd: ROOT, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], maxBuffer: 16 << 20 });
  } catch { out = ""; }   // exit 1: nothing matched
  const SETTING = { POOL_SIZE: "pool_size", MAX_OVERFLOW: "max_overflow" };
  const found = {};
  for (const record of out.split("\n")) {
    // git grep's `path:lineno:line`: only the line is read for settings, so a path that happens to
    // spell "pool_size=5" can never be parsed as one.
    const r = record.match(/^(.+?):(\d+):(.*)$/);
    if (!r) continue;
    const [, path, lineno, text] = r;
    if (_isTestPath(path) || text.trimStart().startsWith("#")) continue;
    for (const m of text.matchAll(POOL_SET)) {
      const key = m[1] || SETTING[m[3]];
      const value = parseInt(m[2] ?? m[4], 10);
      const svc = _serviceOf(path) || "*";
      const own = (found[svc] ||= {});
      if (!own[key] || value > own[key].value) own[key] = { value, where: `${path}:${lineno}` };
    }
  }
  return found;
}

function _helmReplicas(key) {
  const vals = join(ROOT, "meetings", "shared", "deploy", "helm", "charts", "vexa", "values.yaml");
  if (!existsSync(vals)) return null;
  const lines = readFileSync(vals, "utf8").split("\n");
  const start = lines.findIndex((l) => l.replace(/\s+$/, "") === `${key}:`);
  if (start < 0) return null;
  for (let i = start + 1; i < lines.length; i++) {
    if (/^[A-Za-z0-9_]+:/.test(lines[i])) break;               // next top-level key → left the block
    const m = lines[i].match(/^\s+replicaCount:\s*(\d+)/);
    if (m) return parseInt(m[1], 10);
  }
  return null;
}

function gateDbBudget() {
  const budgetPath = join(ROOT, "meetings", "shared", "deploy", "db-budget.json");
  if (!existsSync(budgetPath)) return fail(["gate:db-budget — meetings/shared/deploy/db-budget.json missing (the connection-budget accounting, #529)"]);
  let budget;
  try { budget = JSON.parse(readFileSync(budgetPath, "utf8")); }
  catch (e) { return fail([`gate:db-budget — meetings/shared/deploy/db-budget.json is not valid JSON — ${e.message}`]); }

  const errs = [];
  const declared = new Set(Object.keys(budget.services || {}));
  const actual = _dbHoldingServices();
  for (const s of actual) if (!declared.has(s)) errs.push(`'${s}' constructs a Postgres engine but is absent from db-budget.json — account for it (replicas × pool)`);
  for (const s of declared) if (!actual.has(s)) errs.push(`db-budget lists '${s}' but no non-test source constructs a DB engine there — remove it or fix the name`);

  const explicit = _explicitPool();
  for (const [svc, keys] of Object.entries(explicit)) {
    if (svc === "*" || declared.has(svc)) continue;
    for (const { value, where } of Object.values(keys))
      errs.push(`'${svc}' sets a pool of ${value} (${where}) but is absent from db-budget.json — account for it (replicas × pool)`);
  }
  let total = Number(budget.reserved || 0);
  const rows = [];
  for (const [svc, cfg] of Object.entries(budget.services || {})) {
    const replicas = _helmReplicas(cfg.helm_key);
    if (replicas === null) { errs.push(`${svc}: could not read replicaCount for helm key '${cfg.helm_key}' in values.yaml`); continue; }
    for (const key of ["pool_size", "max_overflow"]) {
      const set = [explicit[svc]?.[key], explicit["*"]?.[key]].filter(Boolean).sort((a, b) => b.value - a.value)[0];
      if (set && set.value > cfg[key])
        errs.push(`${svc}: code sets ${key}=${set.value} (${set.where}) but db-budget declares ${cfg[key]} (under-count)`);
    }
    const ceiling = Number(cfg.pool_size || 0) + Number(cfg.max_overflow || 0);
    const conns = replicas * ceiling;
    total += conns;
    rows.push(`${svc} ${replicas}×${ceiling}=${conns}`);
  }
  const limit = Number(budget.max_connections);
  if (!errs.length && total > limit)
    errs.push(`Σ ${total} connections EXCEEDS max_connections ${limit} — [${rows.join(", ")}, reserved ${budget.reserved}]. Reduce replicas/pool, raise the DB limit, or enable pgbouncer.`);

  if (errs.length) return fail(["db-budget (#529, the 2026-04-21 outage shape) — connection-budget violations:", ...errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:db-budget — Σ ${total}/${limit} connections fits [${rows.join(", ")}, reserved ${budget.reserved}]`);
  return true;
}

// gate:lite-makefile (#581) — no comment line inside a `\`-continued recipe block in
// meetings/shared/deploy/lite/Makefile or the file it includes, mk/image.mk. A bare `#` recipe line without a trailing `\` ENDS the continuation, so
// make runs the rest in a separate shell where the block's variables are lost (the empty-$IMG
// class: `docker run … $IMG` with no image); with a trailing `\` the shell comment swallows the
// continued line instead. Either way the block silently breaks — commentary belongs ABOVE the
// recipe, in `##` doc lines. Green-on-empty if the Makefile is absent.
function gateLiteMakefile() {
  const lite = join(ROOT, "meetings", "shared", "deploy", "lite");
  if (!existsSync(join(lite, "Makefile"))) { console.log("  ✓ gate:lite-makefile — no meetings/shared/deploy/lite/Makefile (green-on-empty)"); return true; }
  const errs = [];
  for (const name of ["Makefile", "mk/image.mk"]) {
    const lines = readFileSync(join(lite, name), "utf8").split("\n");
    let cont = false;  // the previous RECIPE line ended with `\` — we are inside a continued block
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      const recipe = line.startsWith("\t");
      if (recipe && cont && line.trim().startsWith("#"))
        errs.push(`meetings/shared/deploy/lite/${name}:${i + 1} — comment line inside a \`\\\`-continued recipe block (orphans the rest of the block's shell state; move it above the recipe as a \`##\` doc line)`);
      cont = recipe && line.replace(/\s+$/, "").endsWith("\\");
    }
  }
  if (errs.length) return fail(["lite-makefile (#581, the empty-$IMG class):", ...errs.map((e) => "   " + e)]);
  console.log("  ✓ gate:lite-makefile — no comment lines inside continued recipe blocks (meetings/shared/deploy/lite/Makefile, mk/image.mk)");
  return true;
}


// gate:domain-doors (P9, ADR-0037) — the HTTP twin of gate:graph-py. `gate:graph` bans a
// cross-domain IMPORT and there are none; every cross-domain edge on this tree is a DOOR — an
// env-configured base URL plus an HTTP call — and until this gate none of the suite read one. So
// "identity is the only shared dependency; meetings, agents and flows work independently and in
// any configuration" was a stated intent, not a property of the code.
//
// A domain may name its own door, identity's, and the runtime primitive's. Another domain's door
// needs a DECLARATION — class `capability` with a degrade in that domain's config contract (the
// #1453 `domain_present` pattern) — or a PUBLISH edge into flows. The edge and the clients reach a
// domain only through a declared route binding (routes.v1 / mcp.tools.v1). The rule, the scanner
// and the reasons live in shared/checks/tree/domain-doors.mjs, measured against ADR-0037's figure; the
// doors already open on the line live
// in shared/checks/settings/domain-doors.allow.json, each pinned to path:line and each naming what
// closes it — checked in BOTH directions, so a stale entry is a failure and the list cannot rot.
function gateDomainDoors() {
  let res;
  try { res = checkDomainDoors(ROOT); }
  catch (e) { return fail([`domain-doors: the checker itself failed — ${errText(e).slice(0, 800)}`]); }
  const errs = [];
  for (const v of res.violations)
    errs.push(`${v.site} — ${v.from} → ${v.to} (${v.door}): ${v.why}`);
  for (const e of res.stale)
    errs.push(`STALE allowlist entry: ${e.door} in ${e.path} (${e.from} → ${e.to}) no longer matches any violation — DELETE it from ${DOORS_ALLOW}. The list is the migration backlog, not a permanent exemption.`);
  if (errs.length) return fail([`domain-doors (P9, ADR-0037) — undeclared cross-domain doors:`, ...errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:domain-doors — ${res.sites.length} door site(s) · every cross-domain door declared or allowlisted (${res.allowlisted} on the dated backlog in ${DOORS_ALLOW})`);
  return true;
}

// gate:calm (P23) — shared/docs/calm/architecture.calm.json is valid FINOS CALM 1.2, conforms to the meeting-intelligence
// pattern, and every control it names resolves to a requirement schema in this repository. The
// resolution check runs first and offline, so an unresolvable control fails without reaching
// calm-cli (which skips a requirement its loader cannot find); then the pinned calm-cli validates
// the model and every control config against its schema, and the model against the pattern.
// The rules and their reasons live in shared/checks/tree/calm.mjs.
function gateCalm() {
  const res = checkCalmControls(ROOT);
  if (res.errs.length) return fail([`calm — controls that do not resolve (a control nobody can check):`, ...res.errs.map((e) => "   " + e)]);
  const cli = runCalmCli(ROOT);
  if (cli.errs.length) return fail([`calm — calm-cli ${CALM_CLI_VERSION} validate:`, ...cli.errs.map((e) => "   " + e)]);
  const warn = [...new Set(cli.warnings.map((w) => w.replace(/^[a-z]+: /, "")))];
  console.log(`  ✓ gate:calm — CALM 1.2 · calm-cli ${CALM_CLI_VERSION} · ${res.requirements} control requirement(s) resolve to ${res.schemas.length} in-repo schema(s) and validate · pattern conforms · 0 errors, ${warn.length} warning(s)${warn.length ? ` (${warn.join("; ")})` : ""}`);
  return true;
}

// gate:bank-profile (P24 at P19 altitude) — the restricted reference environment: a kind cluster with
// Calico, Pod Security `restricted` plus a restricted-v2 SCC emulation, an egress allowlist, a
// corporate CA and the bank's own Postgres, whose user holds no role right; helm install as a
// namespace-scoped deployer, then a user, a key and a meeting bot's transcript. bank-ready = this green on the exact release sha. OPERATOR-RUN
// release gate (a cluster and ~6 GB of images): OPT-IN, green-or-skip in `all`; runs ONLY when
// BANK_PROFILE=1 and IMAGE_TAG names the release's locally present images.
function gateBankProfile() {
  if (process.env.BANK_PROFILE !== "1") {
    console.log("  ✓ gate:bank-profile — opt-in release gate (BANK_PROFILE=1 + IMAGE_TAG=<release images>) → skip");
    return true;
  }
  if (!process.env.IMAGE_TAG) return fail(["gate:bank-profile — BANK_PROFILE=1 needs IMAGE_TAG (the release's vexaai/* images and vexaai/mock-bot at that tag)"]);
  const r = spawnSync(join(ROOT, "meetings", "shared", "deploy", "helm", "tests", "hardened-cluster", "run.sh"), ["all"], { cwd: ROOT, stdio: "inherit" });
  if (r.status !== 0) return fail([`gate:bank-profile — the bank profile is red (exit ${r.status}); the report is in the run's output above`]);
  console.log("  ✓ gate:bank-profile — bank profile green: install, posture and meeting");
  return true;
}
// gate:image-sources — every path a Dockerfile copies from its context exists (release/image-sources.mjs).
// Reads files, runs no docker: a COPY of a removed folder otherwise fails only when the image is made.
function gateImageSources() {
  const { missing, images, sources } = checkImageSources(ROOT);
  if (missing.length) return fail(["image-sources — a Dockerfile copies what its context does not hold:", ...missing.map((m) => "   " + describeImageSource(m))]);
  console.log(`  ✓ gate:image-sources — ${sources} copied source(s) in ${images} Dockerfile(s), every one there`);
  return true;
}
// gate:docs-links — every docs page compiles and every internal link resolves. `mint broken-links`
// EXITS 0 when it cannot parse a page ("Unable to parse <page> - … Expected a closing tag for <ext>")
// and then checks nothing, so its exit code alone proved nothing: a page with a bare `<placeholder>`
// in prose shipped with an empty body. This gate reads the output and fails on a parse error, on a
// reported broken link, and on any run that does not end in the tool's own success line. Links to the
// repository's files on GitHub are held to this tree, which the tool does not look at.
function gateDocsLinks() {
  const cwd = join(ROOT, "shared", "docs", "docs");
  if (!existsSync(join(cwd, "docs.json"))) return fail(["gate:docs-links — shared/docs/docs/docs.json not found"]);
  try { JSON.parse(readFileSync(join(cwd, "docs.json"), "utf8")); }
  catch (e) { return fail([`gate:docs-links — shared/docs/docs/docs.json does not parse: ${e.message}`]); }
  const r = spawnSync("npx", ["-y", `mint@${MINT_VERSION}`, "broken-links"], { cwd, encoding: "utf8", maxBuffer: 64 << 20 });
  const out = `${r.stdout || ""}\n${r.stderr || ""}`.replace(/\x1b\[[0-9;]*[A-Za-z]/g, "");
  const errs = judgeMintOutput(r.status, out);
  const pages = trackedFiles(ROOT).filter((p) => p === "README.md" || (p.startsWith("shared/docs/") && /\.(mdx?|txt)$/.test(p)))
    .map((path) => ({ path, text: readFileSync(join(ROOT, path), "utf8") }));
  errs.push(...judgeRepoLinks(pages, (p) => existsSync(join(ROOT, p)), readFileSync(join(ROOT, "VERSION"), "utf8").trim()));
  if (errs.length) return fail(["gate:docs-links —", ...errs]);
  console.log("  ✓ gate:docs-links — every docs page compiles and no link is broken");
  return true;
}

// gate:fact-parity (P23 — one writer per fact) — the generalisation of the ONE control case in this
// repository. `config_preflight.py` is vendored byte-identically into the credential broker and has
// never drifted, because check 2 of gate:config-contract fails the build on byte-inequality. Every other
// multiply-written fact in the tree either has drifted or is one edit away — the 2026-09-03 SSOT
// survey found an entity slug with three implementations that already resolve a non-ASCII name to
// two different filenames, a "live meeting" status set with ten declarations and four memberships,
// and four comments asserting that copies are "kept identical on purpose" beside copies that are not.
//
// shared/checks/parity.json names each fact and where it is written. A fact is ENFORCED (every site must
// agree — the teeth) or on the DRIFT LEDGER (it has already disagreed and agreeing needs a product
// decision, so the gate records both answers, names the decision, and refuses to let either side
// move silently). The gate does not pick winners: a gate that guesses a product decision makes the
// wrong answer permanent and calls it enforcement.
function gateFactParity() {
  let res;
  try { res = checkParity(ROOT); }
  catch (e) { return fail([`fact-parity: the checker or ${PARITY_MANIFEST} itself failed — ${errText(e).slice(0, 800)}`]); }
  if (!(res.manifest.facts || []).length) { console.log("  ✓ gate:fact-parity — no parity manifest yet (green-on-empty)"); return true; }
  if (res.errs.length) return fail([`fact-parity (P23, one writer per fact) — facts written twice that disagree:`, ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:fact-parity — ${res.enforced.length} enforced fact(s) agree across ${res.enforced.reduce((n, f) => n + f.sites.length, 0)} site(s) · ${res.ledger.length} on the drift ledger, each pinned and naming its pending decision (\`node shared/checks/tree/parity.mjs --ledger\`)`);
  return true;
}

// gate:vendor-payload (P17, ADR-0039) — the optional operator-supplied native meeting runtime is not a
// dependency, and P17 allows it only on conditions this gate proves: no tracked payload (archives
// included); the native-sdk-exclusion block, deny-by-default under native-meeting/native/, byte-identical
// in .gitignore and both image build contexts (a parity fact); no manifest, image recipe, workflow,
// Makefile or shell script that fetches or builds it; only the declared subprocess loads an addon;
// nothing a stock install runs or declares names it, bar named and reasoned mentions; and every library a
// binding.gyp links logged in license-exceptions.json. The rule and its reasons live in
// shared/checks/tree/vendor-payload.mjs.
function gateVendorPayload() {
  let res;
  try { res = checkVendorPayload(ROOT); }
  catch (e) { return fail([`vendor-payload: the checker itself failed — ${errText(e).slice(0, 800)}`]); }
  if (res.errs.length) return fail([`vendor-payload (P17, ADR-0039) — the optional native runtime leaked into what Vexa ships:`, ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:vendor-payload — ${res.tracked} tracked file(s), no native payload · ${NATIVE_DIR}/ denies by default in .gitignore and both build contexts (${res.probes} probes ignored, ${res.reincluded} source file(s) re-included) · ${res.scanned} stock file(s) and ${res.installers} manifest(s) name no native path · linked ${res.linked.join(", ") || "nothing"}, each logged`);
  return true;
}

// gate:host-demands (P24 — least demand on the host, fewest primitives) — every host-level demand an
// install makes of the operator's platform (a hostPath, a host namespace, root, an added capability,
// the container engine's socket, a DaemonSet or ClusterRole, a database superuser/CREATEDB/CREATEROLE/
// extension) is a shared/checks/settings/host-demands.json entry pointing at a row of the platform-requirements table
// the operator reads. A new demand fails until it is either made unnecessary or listed with its reason;
// an entry whose demand is gone fails too, so the list only shrinks. The rule lives in
// shared/checks/tree/host-demands.mjs.
function gateHostDemands() {
  let res;
  try { res = checkHostDemands(ROOT); }
  catch (e) { return fail([`host-demands: the checker or ${HOST_DEMANDS_LEDGER} itself failed — ${errText(e).slice(0, 800)}`]); }
  if (res.errs.length) return fail([`host-demands (P24, least demand on the host) — a demand on the operator's platform that the requirements table does not carry:`, ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:host-demands — ${res.files} install file(s) scanned · ${res.sites} (file, demand) pair(s), each listed in ${HOST_DEMANDS_LEDGER} against one of ${res.rows} rows of ${HOST_DEMANDS_TABLE}`);
  return true;
}

// gate:brain-packages — every test of the installer and of the open packages but the one on a real brain; the example
// packages compile, install in order into the installer's stand-in and draw only what the page can draw, and the page
// reads records as the installer's reference reader does. Asks no service; one test starts a database of its own, where
// PostgreSQL's programs are on the PATH, and says it is skipped elsewhere.
const BRAIN_PYTHON = ["uv", "run", "--no-project", "--with-requirements", "brain/core/api/requirements.txt", "python"];
function gateBrainPackages() {
  for (const [cmd, ...args] of [
    [...BRAIN_PYTHON, "brain/installer/run_tests.py"],
    [...BRAIN_PYTHON, "brain/installer/alone.py", "base", "shell", "starter"],
    ["node", "--test", "brain/installer/pkg/tests/small/shell/tests/read_test.mjs"],
  ]) {
    const r = spawnSync(cmd, args, { cwd: ROOT, encoding: "utf8", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
    if (r.status !== 0) return fail([`gate:brain-packages — ${args.at(-1)}:\n${`${r.stdout || ""}${r.stderr || r.error || ""}`.slice(-2000)}`]);
  }
  console.log("  ✓ gate:brain-packages — the example packages compile, install into the stand-in and read as the page reads them");
  return true;
}

// gate:brain-install — the documented install, run as written on a brain made for it: a PostgreSQL of its own on a
// free loopback port, core/install.sh, brain-api, then brain/packages/README.md's commands from a git clone and
// from a released copy without git, then every tool of the packages. GREEN-OR-SKIP: needs PostgreSQL's server
// programs on the PATH, or their folder in PG_BIN.
function gateBrainInstall() {
  const found = [process.env.PG_BIN, ...(process.env.PATH || "").split(":")].some((d) => d && existsSync(join(d, "initdb")));
  if (!found) { console.log("  ⚠ gate:brain-install — SKIPPED: no PostgreSQL server programs (PATH or PG_BIN)"); return true; }
  const r = spawnSync(BRAIN_PYTHON[0], [...BRAIN_PYTHON.slice(1), "brain/packages/tests/test_on_a_real_brain.py"],
    { cwd: ROOT, encoding: "utf8", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
  if (r.status !== 0) return fail([`gate:brain-install — brain/packages/tests/test_on_a_real_brain.py:\n${`${r.stdout || ""}${r.stderr || r.error || ""}`.slice(-3000)}`]);
  console.log("  ✓ gate:brain-install — the documented install and every tool of the packages work on a new brain");
  return true;
}

// gate:brain-sealed — what the brain's parts promise each other changes only on purpose: the served API and the
// contracts equal their seals, and the SQL has a schema step for each change, so the migration and brain-api
// expect the same version. Runs each fast line of brain/shared/checks/parts that needs no tool. brain-install shows
// the same on a real brain: its API answers ready only on that version.
function gateBrainSealed() {
  const lines = readFileSync(join(ROOT, "brain", "shared", "checks", "parts"), "utf8").split("\n").filter((l) => /^[^#\s]/.test(l));
  const parts = lines.map((l) => l.split("|").map((x) => x.trim())).filter(([, when, needs]) => when === "fast" && needs === "-");
  const missing = ["seal", "schema steps"].filter((n) => !parts.some(([name]) => name === n));
  if (missing.length) return fail([`gate:brain-sealed — brain/shared/checks/parts has no line for: ${missing.join(", ")}`]);
  for (const [name, , , ...command] of parts) {
    const r = spawnSync("bash", ["-c", command.join("|")], { cwd: join(ROOT, "brain"), encoding: "utf8", env: { ...process.env, PYTHONDONTWRITEBYTECODE: "1" } });
    if (r.status !== 0) return fail([`gate:brain-sealed — ${name} (brain/shared/checks/parts):\n${`${r.stdout || ""}${r.stderr || r.error || ""}`.slice(-2000)}`]);
  }
  console.log(`  ✓ gate:brain-sealed — ${parts.map(([name]) => name).join(", ")}`);
  return true;
}

// gate:brain-meetings (P2, P4) — brain reaches the meetings system only as a client of its public
// API and as a receiver of its webhooks, and the two deploy apart. Every meetings path the broker's pin
// file names is in api.v1 (or is the ws.v1 address), and the example hook of the broker's contract and
// webhook.v1 accept each other's examples. The hook the Connection really declares is pinned by hash and
// is not read, nor is LEGACY in the broker's hook_specs.py. What the check reads, and what it cannot see,
// is in shared/checks/across-systems/brain-meetings.mjs.
function gateBrainMeetings() {
  let res;
  try { res = checkBrainMeetings(ROOT); }
  catch (e) { return fail([`brain-meetings: the checker itself failed — ${errText(e).slice(0, 800)}`]); }
  if (res.errs.length) return fail([`brain-meetings (P2, P4) — the brain and the meetings contracts disagree:`, ...res.errs.map((e) => "   " + e)]);
  console.log(`  ✓ gate:brain-meetings — ${res.calls} meetings path(s) the brain names are published · ${res.events} kept event(s) and ${res.goldens} webhook.v1 golden(s) fit the broker contract's example hook · not read, pinned by hash only: the hook the Connection declares and ${res.hashed} call(s)`);
  return true;
}

const GATES = {
  readme: gateReadme,
  "lite-makefile": gateLiteMakefile,
  "docs-version": gateDocsVersion,
  "product-version": gateProductVersion,
  "docs-links": gateDocsLinks,
  dataflow: gateDataflow,
  calm: gateCalm,
  isolation: gateIsolation,
  "isolation-py": gateIsolationPy,
  exports: gateExports,
  graph: gateGraph,
  "graph-py": gateGraphPy,
  schema: gateSchema,
  "contract-version": gateContractVersion,
  "config-contract": gateConfigContract,
  "db-schema": gateDbSchema,
  "db-budget": gateDbBudget,
  python: gatePython,
  stack: gateStack,
  node: gateNode,
  health: gateHealth,
  access: gateAccess,
  tracing: gateTracing,
  replay: gateReplay,
  telemetry: gateTelemetry,
  eval: gateEval,
  licenses: gateLicenses,
  "image-licenses": gateImageLicenses,
  "runtime-parity": gateRuntimeParity,
  compose: gateCompose,
  "execution-env": gateExecutionEnv,
  "test-isolation": gateTestIsolation,
  "arch-report": gateArchReport,
  capabilities: gateCapabilities,
  "compose-stress": gateComposeStress,
  "compose-chaos": gateComposeChaos,
  "bank-profile": gateBankProfile,
  "eval-baseline": gateEvalBaseline,
  "contract-conformance": gateContractConformance,
  "domain-doors": gateDomainDoors,
  "image-sources": gateImageSources,
  "fact-parity": gateFactParity,
  "vendor-payload": gateVendorPayload,
  "host-demands": gateHostDemands,
  "brain-meetings": gateBrainMeetings,
  "brain-packages": gateBrainPackages,
  "brain-install": gateBrainInstall,
  "brain-sealed": gateBrainSealed,
};

const which = process.argv[2] || "all";

// `seal` (not a gate) — (re)freeze the current published contracts into meetings/shared/checks/seals/contracts.json.
// Run when re-sealing a back-compatible change (contract review).
if (which === "seal") {
  const seal = {};
  for (const d of contractVersionDirs().sort()) seal[rel(d).replace(/\\/g, "/")] = schemaHash(d);
  writeFileSync(SEAL_FILE, JSON.stringify(seal, null, 2) + "\n");
  console.log(`sealed ${Object.keys(seal).length} contract(s) → ${rel(SEAL_FILE)}`);
  process.exit(0);
}
// `seal-schema` (not a gate) — freeze the current DB schema (tables, columns, indexes, constraints) into meetings/shared/checks/seals/schema.json.
// Run ONLY after a deliberately-reviewed model change (the diff of meetings/shared/checks/seals/schema.json IS the review).
if (which === "seal-schema") {
  const digest = execSync("python3 shared/checks/tree/schema_digest.py", { cwd: ROOT }).toString();
  writeFileSync(SCHEMA_SEAL, digest.endsWith("\n") ? digest : digest + "\n");
  const flat = _flattenSchema(JSON.parse(digest));
  const tables = new Set(Object.keys(flat).map((k) => k.split(".")[0]));
  const extra = Object.keys(flat).filter((k) => k.split(".").pop().startsWith("__")).length;
  console.log(`sealed DB schema — ${Object.keys(flat).length - extra} columns and ${extra} index and constraint entries across ${tables.size} table(s) → ${rel(SCHEMA_SEAL)}`);
  process.exit(0);
}
// `seal-arch` (not a gate) — stamp the chart's canonical hash as the new asserted-true baseline.
// Run after deliberately reviewing a change to shared/docs/calm/architecture.calm.json (the diff is the review surface).
if (which === "seal-arch") {
  const h = archHash();
  writeFileSync(ARCH_SEAL, JSON.stringify({ "shared/docs/calm/architecture.calm.json": h }, null, 2) + "\n");
  console.log(`sealed shared/docs/calm/architecture.calm.json (${h.slice(0, 12)}…) → ${rel(ARCH_SEAL)}`);
  // Regenerate the concise DSL projection from the same baseline so it never lags the seal.
  execSync("node shared/checks/tree/arch-dsl.mjs --write", { cwd: ROOT, stdio: "inherit" });
  process.exit(0);
}
// `fast` — what a push and a pull request are checked with: every check that reads the tree and needs no service, no test
// run and no network, all at once. Each runs exactly as `gates.mjs <gate>` does (the light ones share a
// process), so one can be re-run alone. A gate that takes a second or more is not for this list: make it
// faster or leave it to the full suite. gate:contract-conformance runs pytest; gate:python has it.
const FAST = ["schema 0/4", "schema 1/4", "schema 2/4", "schema 3/4", "fact-parity", "licenses", "graph", "isolation",
  "config-contract", "dataflow", "domain-doors", "product-version", "capabilities", "brain-meetings", "isolation-py,graph-py,test-isolation", "readme,exports,contract-version,execution-env",
  "vendor-payload,docs-version,db-schema,lite-makefile,image-sources"];
const FAST_GATES = [...new Set(FAST.flatMap((j) => j.split(" ")[0].split(",")))];
if (which === "fast") {
  const started = performance.now();
  const results = await Promise.all(FAST.map((job) => new Promise((done) => {
    const [gate, share] = job.split(" ");
    const t = performance.now(); let out = "";
    const child = spawn(process.execPath, [join(ROOT, "shared", "checks", "gates.mjs"), gate], { cwd: ROOT, env: { ...process.env, GATE_GRAPH_QUICK: "1", ...(share ? { GATE_SHARE: share } : {}) } });
    child.stdout.on("data", (c) => { out += c; }); child.stderr.on("data", (c) => { out += c; });
    child.on("error", (e) => done({ job, gate, ok: false, out: String(e), s: 0 }));
    child.on("close", (code) => done({ job, gate, ok: code === 0, out, s: (performance.now() - t) / 1000 }));
  })));
  if (process.argv.includes("--times")) for (const r of [...results].sort((a, b) => b.s - a.s)) console.log(`  ${r.s.toFixed(2)}s ${r.job}`);
  const red = new Set();
  for (const r of results.filter((x) => !x.ok)) {
    // A process that failed without naming its gate takes every gate it held with it.
    const named = [...r.out.matchAll(/^✗ gate:(\S+) FAILED$/gm)].map((m) => m[1]);
    for (const g of named.length ? named : r.gate.split(",")) red.add(g);
    console.error(r.out.trim() || `✗ gate:${r.gate} died without a word`);
  }
  if (red.size) console.error(`\n✗ red: ${[...red].join(", ")} — re-run one alone: node shared/checks/gates.mjs ${[...red][0]}`);
  console.log(`${red.size ? "❌" : "✅"} ${FAST_GATES.length - red.size} of ${FAST_GATES.length} fast checks green in ${((performance.now() - started) / 1000).toFixed(2)}s`);
  process.exit(red.size ? 1 : 0);
}
const run = which === "all" ? Object.keys(GATES) : which.split(",");
if (run.some((g) => !GATES[g])) { console.error(`unknown gate: ${which}`); process.exit(2); }
// Every gate reads the tree under the folder it is run from, and one that finds nothing there to read is
// green, so a run from outside a checkout says so.
if (!existsSync(join(ROOT, "shared", "checks", "gates.mjs")))
  console.error(`⚠ gates: ${ROOT} holds no shared/checks/gates.mjs — it is not the root of a checkout, and a gate that finds nothing to read there is green. Run from the root of the checkout.`);
console.log(`\n▶ gates: ${run.join(", ")}`);
const ok = run.map((g) => { const green = GATES[g](); if (!green) console.error(`✗ gate:${g} FAILED`); return green; }).every(Boolean);
console.log(ok ? "\n✅ gates green\n" : "\n❌ gates failed\n");
process.exit(ok ? 0 : 1);
