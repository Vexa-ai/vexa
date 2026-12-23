#!/usr/bin/env node
/**
 * The Python modular-monolith boundary checker — the Python twin of the TS bricks'
 * scripts/check-isolation.js + shared/checks/settings/.dependency-cruiser.cjs (ARCHITECTURE.md §3/§4, P2/P3).
 *
 * One DRY scan over every Python package's src/**\/*.py drives BOTH Python gates:
 *   --mode=isolation : a sibling-package import is a RED unless the import is the package's
 *                      OWN top-level module, a DECLARED pyproject dependency, or an entry in the
 *                      explicit ALLOWED_EDGES table below. (stdlib / third-party deps are not
 *                      sibling modules → never flagged.) Reports the offending file path.
 *   --mode=graph     : encode the allowed cross-package DAG. The graph of REAL src→src edges must
 *                      be acyclic AND every edge must be a listed ALLOWED_EDGES entry; an unlisted
 *                      edge or a cycle is a RED.
 *
 * GREEN-ON-EMPTY: no Python packages → green (mirrors the other gates).
 *
 * The v0.12 Python packages and their src/ module names. A package is a pyproject.toml over a src/,
 * and a package may hold MORE THAN ONE top-level module — every one of them is a sibling name:
 *   vexa_runtime · vexa_transcription · vexa_shared · vexa_gateway · conformance · meeting_api ·
 *   vexa_identity · identity_core · agent_api ·
 *   core/flows, one package over seven: flows · flows_defs · flows_integrations · flows_schema ·
 *     flows_steps · flows_timeline · flows_worker
 * (P2 folded the standalone transcription_collector INTO meeting_api — that package is gone.)
 *
 * Why a curated allowed-edges table instead of reading pyproject `dependencies`: the only legit
 * cross-package edges (conformance → vexa_gateway, conformance → meeting_api) are wired
 * via pytest `pythonpath`, NOT declared as pip dependencies — so the table is the authority.
 * vexa_runtime must import NOTHING from the others but the shared library, which imports none of them.
 */
import { readdirSync, readFileSync, existsSync, statSync } from "node:fs";
import { join, relative, dirname, sep } from "node:path";
import { fileURLToPath } from "node:url";

// --root=<dir> reads another tree: the tests plant a forbidden import in one.
const ROOT = (process.argv.find((a) => a.startsWith("--root=")) || "").slice(7) ||
  join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const SKIP = new Set(["node_modules", "dist", ".turbo", "__pycache__", ".venv"]);
const skippable = (n) => n.startsWith(".") || SKIP.has(n);

// The trees that may hold Python packages (not services/).
// `core/flows` was missing from this list for as long as the domain has existed, so its 21k lines
// were the only Python in `core/` that gate:isolation-py, gate:graph-py and gate:test-isolation had
// never read — the domain whose own README states the strictest boundary rule in the tree ("the
// engine imports stdlib only at module scope") was the one nothing checked.
const ROOTS = ["meetings", "core/agent", "core/flows", "core/signals"];

// ── allowed cross-package edges ───────────────────────────────────────────────────────────────
// importer-module → set of sibling modules it MAY import (src→src). Each edge carries a reason so
// the table reads as the seam contract. Everything not listed is forbidden.
const ALLOWED_EDGES = {
  // The gateway behavioural conformance harness (test lane) drives the SHIPPED apps: it imports the
  // production gateway + the production (now UNIFIED) meeting-api to assert against real code,
  // one-way. P2 folded the standalone transcription-collector INTO meeting-api, so the harness now
  // drives meeting_api.create_app (its collector module) one hop downstream of the gateway.
  conformance: {
    vexa_gateway: "test→prod: conformance drives the shipped vexa_gateway.create_app / run_multiplex / logs",
    vexa_meeting_api: "test→prod: the same meeting-api under its package's name",
    meeting_api: "test→prod: conformance drives the shipped, unified meeting_api.create_app (folded-in collector, one hop downstream)",
  },
  // PRE-ALLOWED shared-DB-models edge: meeting-api MAY re-export vexa_identity.schema.models (the
  // SQLAlchemy source-of-truth). Kept declared so the gate stays green should that edge land, but
  // meeting-api currently does NOT take it — it mirrors the models in meeting_api.sessions.models
  // (the self-contained per-service mirror, like obs.py), so no real meeting_api → vexa_identity edge
  // exists today (gate:graph reports zero such edge).
  meeting_api: {
    vexa_identity: "shared SQLAlchemy models — vexa_identity.schema.models is the DB source-of-truth (pre-allowed; currently mirrored, not imported)",
  },
};

// meetings/shared/library: every part of meetings may import it, and it imports none of them.
const SHARED_LIBRARY = "vexa_shared";
const allowed = (from, to, pkg) => ALLOWED_EDGES[from]?.[to] ||
  (to === SHARED_LIBRARY && relative(ROOT, pkg.dir).split(sep)[0] === "meetings" && "the library the services of meetings share");

// ── discover packages: pyproject dir → { module, srcDir, deps } ───────────────────────────────
function walkDirs(dir, acc = []) {
  let names;
  try { names = readdirSync(dir); } catch { return acc; }
  for (const n of names) {
    if (skippable(n)) continue;
    const p = join(dir, n);
    let s; try { s = statSync(p); } catch { continue; }
    if (s.isDirectory()) { acc.push(p); walkDirs(p, acc); }
  }
  return acc;
}

/** EVERY top-level module of a package — each dir under src/ holding an `__init__.py`.
 *
 *  ⚠ This returned ONE name (`mods.length === 1 ? mods[0] : (mods[0] || null)`), and the second
 *  branch of that ternary is the defect: a package with seven modules under src/ was registered by
 *  its alphabetically-first one and the other six were invisible to all three Python gates. Invisible
 *  in the direction that matters — a name absent from SIBLINGS is read as stdlib or third-party, so
 *  an import of `flows_steps` from another package passed as an outside dependency rather than as
 *  the cross-package edge it is. core/flows is that package: `flows`, `flows_defs`,
 *  `flows_integrations`, `flows_schema`, `flows_steps`, `flows_timeline`, `flows_worker`.
 *
 *  A gate that silently narrows its own subject is the expensive kind: it prints VERIFIED over a
 *  scan that never looked. Every module is a sibling name now, and the importing module is read from
 *  the file's own path rather than assumed to be the package's first — so an edge is reported as the
 *  module that actually took it.
 */
function modulesOf(src) {
  return readdirSync(src, { withFileTypes: true })
    .filter((e) => e.isDirectory() && !NOT_MODULES.has(e.name) && existsSync(join(src, e.name, "__init__.py")))
    .map((e) => e.name)
    .sort();
}

// declared pip dependencies (best-effort parse of [project].dependencies) — used to let a future
// DECLARED sibling dep pass without a table entry (today none are declared, table is authority).
function declaredDeps(pkgDir) {
  const txt = readFileSync(join(pkgDir, "pyproject.toml"), "utf8");
  const m = txt.match(/dependencies\s*=\s*\[([\s\S]*?)\]/);
  if (!m) return new Set();
  const names = [...m[1].matchAll(/["']([^"'<>=!~ ]+)/g)].map((x) => x[1].toLowerCase());
  return new Set(names);
}

// Folders beside the modules of a flat package that are no module of it.
const NOT_MODULES = new Set(["tests", "doubles"]);
// Projects that hold tests and scripts and no module of a service.
const NO_MODULES = new Set(["core/agent/services/agent-api", "meetings/shared/deploy/compose/tests",
  "meetings/shared/deploy/lite", "meetings/shared/deploy/storage", "meetings/gateway/tests/meeting-status-ws"]);
// Its tests drive several domains together on purpose; only its code is held to the rule.
const TESTS_ACROSS = new Set(["core/agent"]);
const unread = [];        // projects found with no module to read: a gate that skips one in silence proves nothing
// A test harness whose files stand in its own folder: it is one module, by this name.
const HARNESSES = { "meetings/gateway/tests/conformance": "conformance" };
const isTest = (path) => /(^|\/)(tests|doubles)\//.test(path) || /(^|\/)(conftest|test_[^/]*)\.py$/.test(path);

function discover() {
  const pkgs = [];
  for (const r of ROOTS) {
    const base = join(ROOT, r);
    if (!existsSync(base)) continue;
    for (const d of [base, ...walkDirs(base)]) {
      if (!existsSync(join(d, "pyproject.toml"))) continue;
      // The modules stand in src/, or in the package's own folder with each part's tests inside.
      const srcDir = existsSync(join(d, "src")) ? join(d, "src") : d;
      const flat = srcDir === d;
      const harness = HARNESSES[relative(ROOT, d).split(sep).join("/")];
      const modules = flat && harness ? [harness] : modulesOf(srcDir);
      if (!modules.length) {
        const name = relative(ROOT, d).split(sep).join("/");
        if (!NO_MODULES.has(name)) unread.push(name);
        continue;
      }
      pkgs.push({ dir: d, modules, srcDir, flat, harness: flat && !!harness, testsDir: flat ? d : join(d, "tests"), deps: declaredDeps(d) });
    }
  }
  return pkgs;
}

// every *.py under src/ → its imported top-level module names
function* pyFiles(dir) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    if (skippable(e.name)) continue;
    const p = join(dir, e.name);
    // A package inside another's folder (gateway/tests/conformance) is scanned as its own.
    if (e.isDirectory()) { if (!existsSync(join(p, "pyproject.toml"))) yield* pyFiles(p); }
    else if (e.name.endsWith(".py")) yield p;
  }
}
const IMPORT_RE = /^[ \t]*(?:from[ \t]+([A-Za-z_][\w.]*)[ \t]+import\b|import[ \t]+([A-Za-z_][\w.]*(?:[ \t]*,[ \t]*[A-Za-z_][\w.]*)*))/gm;
function imports(file) {
  const out = [];
  const src = readFileSync(file, "utf8");
  for (const m of src.matchAll(IMPORT_RE)) {
    if (m[1]) out.push(m[1]);                                  // from X[.y] import ...
    else if (m[2]) for (const part of m[2].split(",")) out.push(part.trim());  // import X, Y
  }
  return out.map((s) => s.split(".")[0]).filter(Boolean);      // top-level name only
}

// ── the scan ──────────────────────────────────────────────────────────────────────────────────
const pkgs = discover();
const SIBLINGS = new Set(pkgs.flatMap((p) => p.modules));
const mode = (process.argv.find((a) => a.startsWith("--mode=")) || "--mode=isolation").split("=")[1];

if (unread.length) {
  console.error(`❌ PY-${mode.toUpperCase()} — a Python project with no module this check can read (give its package an __init__.py, or name it in NO_MODULES):\n  ${unread.join("\n  ")}`);
  process.exit(1);
}

if (!pkgs.length) {
  console.log(`✅ PY-${mode.toUpperCase()} — no Python packages yet (green-on-empty)`);
  process.exit(0);
}

const violations = [];   // isolation: forbidden sibling imports
const edges = new Set();  // graph: "importer→imported" real src→src edges
let scanned = 0;

// isolation/graph scan src/ (prod imports); test-isolation scans tests/ (P9 — gate the test lane too,
// so a test can't reach around a contract into a sibling's internals where prod imports can't).
const scanDir = (pkg) => (mode === "test-isolation" ? pkg.testsDir : pkg.srcDir);
for (const pkg of pkgs) {
  if (mode === "test-isolation" && TESTS_ACROSS.has(relative(ROOT, pkg.dir).split(sep).join("/"))) continue;
  const dir = scanDir(pkg);
  if (!existsSync(dir)) continue;
  for (const file of pyFiles(dir)) {
    // In a flat package the tests stand among the source: each scan reads its own half.
    if (pkg.flat && !pkg.harness && isTest(relative(dir, file).split(sep).join("/")) !== (mode === "test-isolation")) continue;
    scanned++;
    // WHICH module took the edge: the first path segment under the scanned dir, so a multi-module
    // package reports the importer that actually exists rather than the package's first module.
    // (For a tests/ scan that segment is a test file or dir, not a module — fall back to the
    // package's own modules, which is what the whole package's tests are attributed to.)
    const seg = relative(dir, file).split(sep)[0];
    const fromMod = pkg.modules.includes(seg) ? seg : pkg.modules[0];
    for (const top of imports(file)) {
      if (pkg.modules.includes(top)) continue;   // own package (intra-package, any of its modules)
      if (!SIBLINGS.has(top)) continue;          // stdlib / third-party — not a sibling package
      // a sibling import. Allowed if a declared pip dep OR a listed allowed-edge.
      edges.add(`${fromMod}→${top}`);
      const declared = pkg.deps.has(top) || pkg.deps.has(top.replace(/_/g, "-"));
      const listed = allowed(fromMod, top, pkg);
      if (!declared && !listed) {
        violations.push(`${relative(ROOT, file)} : ${fromMod} → ${top} (forbidden cross-package import)`);
      }
    }
  }
}

if (mode === "isolation") {
  if (violations.length) {
    console.error("❌ PY-ISOLATION VIOLATION:\n  " + violations.join("\n  "));
    process.exit(1);
  }
  console.log(`✅ PY-ISOLATION VERIFIED — scanned ${scanned} src/*.py across ${pkgs.length} package(s); every sibling import is own-module, declared, or an allowed edge.`);
  process.exit(0);
}

if (mode === "test-isolation") {
  if (violations.length) {
    console.error("❌ PY-TEST-ISOLATION VIOLATION (a test reaches across a module boundary):\n  " + violations.join("\n  "));
    process.exit(1);
  }
  console.log(`✅ PY-TEST-ISOLATION VERIFIED — scanned ${scanned} tests/*.py across ${pkgs.length} package(s); no test imports a sibling's internals (own-module, declared, or an allowed edge only).`);
  process.exit(0);
}

if (mode === "graph") {
  const bad = [];
  // 1) every real edge must be a listed allowed-edge (or a declared pip dep).
  for (const e of edges) {
    const [from, to] = e.split("→");
    const fromPkg = pkgs.find((p) => p.modules.includes(from));
    const declared = fromPkg?.deps.has(to) || fromPkg?.deps.has(to.replace(/_/g, "-"));
    if (!allowed(from, to, fromPkg) && !declared) bad.push(`unlisted edge: ${from} → ${to}`);
  }
  // 2) acyclic (DFS over the real edge set).
  const adj = {};
  for (const e of edges) { const [a, b] = e.split("→"); (adj[a] ||= []).push(b); }
  const WHITE = 0, GREY = 1, BLACK = 2;
  const color = {};
  const stack = [];
  let cycle = null;
  function dfs(n) {
    color[n] = GREY; stack.push(n);
    for (const m of adj[n] || []) {
      if (color[m] === GREY) { cycle = [...stack.slice(stack.indexOf(m)), m].join(" → "); return; }
      if (!color[m] && dfs(m)) return true;
    }
    color[n] = BLACK; stack.pop();
  }
  for (const n of Object.keys(adj)) if (!color[n]) { if (dfs(n)) break; if (cycle) break; }
  if (cycle) bad.push(`cycle: ${cycle}`);
  // 3) vexa_runtime must depend on NOTHING above it; the shared library stands below.
  const above = (adj["vexa_runtime"] || []).filter((m) => m !== SHARED_LIBRARY);
  if (above.length) bad.push(`vexa_runtime must import nothing above — found: ${above.join(", ")}`);

  if (bad.length) { console.error("❌ PY-GRAPH VIOLATION:\n  " + bad.join("\n  ")); process.exit(1); }
  const list = [...edges].sort().join(", ") || "(none — all packages self-contained)";
  console.log(`✅ PY-GRAPH VERIFIED — ${edges.size} cross-package edge(s) acyclic + allow-listed: ${list}`);
  process.exit(0);
}

console.error(`unknown --mode: ${mode}`);
process.exit(2);
