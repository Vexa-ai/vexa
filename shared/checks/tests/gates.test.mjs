// Regression tests for gate:db-budget's two source scans in gates.mjs (#529, #702).
// Run: node --test shared/checks/tests/gates.test.mjs   (CI: the gates.yml `static` job runs shared/checks/**/*.test.mjs
// directly — shared/checks/ is not a workspace package, so `pnpm test` never reaches these files)
//
// These plant real files in a tree and run the real gate as a subprocess, deliberately: the
// defect class here lives in the SHELL PIPELINE, not the parse. A scan that strips the filename
// (`grep -h`) silently disarms every path-based filter downstream of it, and the bare numbers it
// emits still parse perfectly — so a test that stubs the grep and feeds the parse a fixture would
// stay green through exactly the bug it was written to catch. The planted file IS the input
// population: `git grep --untracked` reads the working tree, so a file on disk is a real input.
//
// THE TREE IS THIS FILE'S OWN COPY of the checkout (shared/checks/tests/test-tree.mjs `sandboxTree`), never the
// checkout. Every test file runs in its own process, in parallel, over the real tree; a plant or an
// in-place edit there — even one restored in a `finally` — is a window the others read through. On
// 2026-10-10 publish-edge.test.mjs failed gate:config-contract on the phantom export and the phantom
// mailer read this file had planted. `guardTree` fails any test that leaves the checkout changed.

import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { writeFileSync, readFileSync, rmSync, mkdirSync, mkdtempSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { guardTree, sandboxTree } from "./test-tree.mjs";
import { checkCalmControls, judgeCalmOutput } from "../tree/calm.mjs";

guardTree();
const ROOT = sandboxTree();

// admin-api is declared in meetings/shared/deploy/db-budget.json (pool_size 5 / max_overflow 10), so a literal
// planted here is compared against a real ceiling. The gateway is a real service dir that is NOT
// declared — a create_async_engine there is what a phantom-service error would be read from.
const TEST_FILE = "meetings/identity/tests/test_zz_planted_pool.py";
const PROD_FILE = "meetings/identity/vexa_identity/zz_planted_pool.py";
const PHANTOM_TEST_FILE = "meetings/gateway/tests/test_zz_planted_engine.py";

// two literals on ONE line, both far above every declared ceiling: if either is counted the gate
// must red, and the pair also pins that neither hides behind the other.
const POOL_LITERALS = "configure(url, pool_size=20, max_overflow=30)\n";

// Plants a file, runs fn, and removes EVERYTHING it created — including any directory it had to
// make. An empty leftover dir is invisible to `git status` (git tracks files) but very visible to
// gate:readme, which reads the filesystem: a fixture that leaks one reds a sibling gate later, in
// another run, with no trace of who dropped it. So remember the topmost ancestor that did not
// already exist and prune from there.
function withPlanted(relPath, body, fn) {
  const abs = join(ROOT, relPath);
  const dir = dirname(abs);
  let prune = null;
  for (let d = dir; !existsSync(d); d = dirname(d)) prune = d;
  mkdirSync(dir, { recursive: true });
  writeFileSync(abs, body);
  try {
    return fn();
  } finally {
    rmSync(abs, { force: true });
    if (prune) rmSync(prune, { recursive: true, force: true });
  }
}

function runDbBudget() {
  try {
    return { green: true, out: execFileSync("node", ["shared/checks/gates.mjs", "db-budget"], { cwd: ROOT, encoding: "utf8" }) };
  } catch (e) {
    return { green: false, out: `${e.stdout || ""}${e.stderr || ""}` };
  }
}

const rx = (s) => new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));

// ── the population: production source counts, tests do not ──────────────────────────────────────

test("vacuity control: the committed tree is green (a red here invalidates every row below)", () => {
  const r = runDbBudget();
  assert.equal(r.green, true, `the clean tree already reds — these fixtures prove nothing:\n${r.out}`);
});

test("a pool literal in a test file does NOT red the budget (a test holds no production connections)", () => {
  const r = withPlanted(TEST_FILE, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, true, `a literal in ${TEST_FILE} red the connection budget:\n${r.out}`);
});

test("negative control: the SAME literal in production source DOES red the budget", () => {
  const r = withPlanted(PROD_FILE, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, false, "the gate no longer catches an under-stated budget — the scan is inert");
  assert.match(r.out, /pool_size=20/);
  assert.match(r.out, /max_overflow=30/); // -o keeps the second literal on the line its own record
});

test("the under-count error names the file:line it read the literal from, not just a number", () => {
  const r = withPlanted(PROD_FILE, POOL_LITERALS, runDbBudget);
  assert.match(r.out, rx(`${PROD_FILE}:1`));
});

test("a path that spells a literal is not parsed as one (only the line is read)", () => {
  // The file must CONTAIN a real literal or git grep emits no record for it at all and the parse is
  // never reached — the fixture has to produce `…/pool_size=99_zz.py:1:pool_size=3`. pool_size=3 is
  // UNDER the declared 5, so this can only red if the parse reads the 99 out of the path.
  const weird = "meetings/identity/vexa_identity/pool_size=99_zz.py";
  const r = withPlanted(weird, "configure(url, pool_size=3)\n", runDbBudget);
  assert.equal(r.green, true, `the "99" in the path was parsed as a declared pool:\n${r.out}`);
});

// ── the population's edges: filename heuristics have counterexamples in this tree ───────────────

test("a production file whose path merely CONTAINS test_ is still counted (latest_pool.py)", () => {
  const prod = "meetings/identity/vexa_identity/latest_pool_zz.py";
  const r = withPlanted(prod, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, false, `"latest_pool_zz.py" was read as a test — a production pool literal
    dropped out of the production budget, the one direction this gate must not fail:\n${r.out}`);
});

test("a production file using the *_test.py suffix is still counted (production source may carry it)", () => {
  const prod = "meetings/identity/vexa_identity/zz_config_test.py";
  const r = withPlanted(prod, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, false, `"zz_config_test.py" was read as a test; that suffix alone does not make one:\n${r.out}`);
});

// ── the sibling scan reads the same population (shared _isTestPath) ─────────────────────────────

test("a test-only create_async_engine does not invent a service in the budget", () => {
  const r = withPlanted(PHANTOM_TEST_FILE, "engine = create_async_engine(FAKE_URL)\n", runDbBudget);
  assert.equal(r.green, true, `a test fixture phantomed the gateway into the connection budget:\n${r.out}`);
});

// ── a pool is held to the budget of the service that runs it ────────────────────────────────────

test("a setting default above the budget reds the service that reads it, and only that one", () => {
  const prod = "meetings/meeting-api/vexa_meeting_api/zz_planted_pool.py";
  const body = '    "pool_size": settings.integer("DB_POOL_SIZE", 50),\n    "max_overflow": settings.integer("DB_MAX_OVERFLOW", 10),\n';
  const r = withPlanted(prod, body, runDbBudget);
  assert.equal(r.green, false, `a default pool of 50 in meeting-api stayed green:\n${r.out}`);
  assert.match(r.out, rx(`meeting-api: code sets pool_size=50 (${prod}:1)`));
  assert.doesNotMatch(r.out, /admin-api: code sets/, `admin-api was blamed for meeting-api's pool:\n${r.out}`);
  assert.doesNotMatch(r.out, /max_overflow=10/, `a default at the budget was read as over it:\n${r.out}`);
});

test("a literal in one service's code does not red another service", () => {
  const r = withPlanted(PROD_FILE, POOL_LITERALS, runDbBudget);
  assert.match(r.out, /admin-api: code sets pool_size=20/);
  assert.doesNotMatch(r.out, /meeting-api: code sets/, `meeting-api was blamed for admin-api's pool:\n${r.out}`);
});

test("a setting default is read in either quote and when named, and a comment line is not a setting", () => {
  const prod = "meetings/meeting-api/vexa_meeting_api/zz_planted_pool.py";
  const quoted = withPlanted(prod, "size = settings.integer('DB_POOL_SIZE', default=40)\n", runDbBudget);
  assert.match(quoted.out, rx(`meeting-api: code sets pool_size=40 (${prod}:1)`), quoted.out);
  const comment = withPlanted(prod, '# e.g. settings.integer("DB_POOL_SIZE", 40) or pool_size=40\n', runDbBudget);
  assert.equal(comment.green, true, `a comment was read as a pool:\n${comment.out}`);
});

test("a pool set in a service the budget does not list is RED, naming the service", () => {
  const prod = "meetings/gateway/zz_planted_pool.py";
  const r = withPlanted(prod, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, false, `a pool of 20 in an unlisted service stayed green:\n${r.out}`);
  assert.match(r.out, rx(`'gateway' sets a pool of 20 (${prod}:1) but is absent from db-budget.json`));
});

test("a literal in the shared library counts for every service", () => {
  const shared = "meetings/shared/library/vexa_shared/zz_planted_pool.py";
  const r = withPlanted(shared, POOL_LITERALS, runDbBudget);
  assert.equal(r.green, false, `a shared-library pool of 20 stayed green:\n${r.out}`);
  assert.match(r.out, /admin-api: code sets pool_size=20/);
  assert.match(r.out, /meeting-api: code sets pool_size=20/);
});

// ════════════════════════════════════════════════════════════════════════════════════════════════
// #653 — gate:image-licenses and gate:runtime-parity. Same plant-and-run-the-real-gate discipline: a
// gate that never reds on the input it was written to catch is theatre. These edit a tracked deploy
// file in place, run the real gate as a subprocess, and restore — so each RED is the actual pipeline
// firing, not a stubbed parse. Every fixture is paired with the vacuity control that the clean tree
// is green (a red there would invalidate the fixture below it).
// ════════════════════════════════════════════════════════════════════════════════════════════════

// `cwd` IS the gate's root — gates.mjs takes `ROOT = process.cwd()` — so a caller can point a gate
// at a fixture tree instead of at the checkout. The script path is absolute for that reason.
function runGate(name, cwd = ROOT) {
  try { return { green: true, out: execFileSync("node", [join(ROOT, "shared", "checks", "gates.mjs"), name], { cwd, encoding: "utf8" }) }; }
  catch (e) { return { green: false, out: `${e.stdout || ""}${e.stderr || ""}` }; }
}
// Temporarily replace `find`→`repl` in a tracked file, run fn, always restore the exact original bytes.
function withEdited(relPath, find, repl, fn) {
  const abs = join(ROOT, relPath);
  const orig = readFileSync(abs, "utf8");
  const edited = orig.replace(find, repl);
  assert.notEqual(edited, orig, `fixture setup: pattern not found in ${relPath} — the test would prove nothing`);
  writeFileSync(abs, edited);
  try { return fn(); } finally { writeFileSync(abs, orig); }
}


// ── gate:config-contract check 6 — the shared lite entrypoint ────────────────────────────
// Checks 3 and 4 walk compose, helm and the supervisord program env in BOTH directions.
// meetings/shared/deploy/lite/entrypoint.sh was read ONLY as check 3's fallback, so it was the one surface, in the
// one direction, that nothing walked: an export whose declaration AND reader were both deleted left
// no refusal and no warning. Measured on the tip before the fix — the same plant was green.
// The edit below is made in this file's private tree, so no other test file can read it.
const LITE_ENTRYPOINT = "meetings/shared/deploy/lite/boot/environment.sh";

test("config-contract vacuity: the committed lite entrypoint is green", () => {
  const r = runGate("config-contract");
  assert.equal(r.green, true, `the clean tree must be green or the fixture below proves nothing:\n${r.out}`);
});

test("a setting that a part of the shared library reads is RED for the services that import that part", () => {
  const planted = (file, line) => withEdited(`meetings/shared/library/vexa_shared/${file}`, /$/, `\n${line}\n`, () => runGate("config-contract")).out;
  const guard = planted("outbound_url/check.py", 'import os; os.getenv("VEXA_PHANTOM_ONE")');
  assert.match(guard, /admin-api: undeclared env read VEXA_PHANTOM_ONE at meetings\/shared\/library\/vexa_shared\/outbound_url\/check\.py/);
  assert.doesNotMatch(guard, /mcp: undeclared env read VEXA_PHANTOM_ONE/, "a service that does not import it was blamed");
  assert.match(planted("settings_check/check.py", 'def x(env): return env.get("VEXA_PHANTOM_TWO")'),
    /runtime: undeclared env read VEXA_PHANTOM_TWO/);
});

test("an entrypoint.sh export that no adopted declaration carries is RED, named by file:line", () => {
  const r = withEdited(LITE_ENTRYPOINT, "\n  export ", "\n  export VEXA_PHANTOM_ENTRY=1\n  export ",
    () => runGate("config-contract"));
  assert.equal(r.green, false, `a phantom lite export passed the contract gate:\n${r.out}`);
  assert.match(r.out, /boot\/environment\.sh:\d+ exports VEXA_PHANTOM_ENTRY/,
    `the failure must name the FILE AND LINE the operator has to open:\n${r.out}`);
});

// ── gate:config-contract — the dashboard, adopted by key family ─────────────────────────────────
// A TypeScript service with no vendored preflight, scanned as `process.env.KEY`, and held to its
// families only: a family key read or set without a declaration is RED.
const DASHBOARD_MAIL = "meetings/clients/dashboard/src/lib/email.ts";

test("a mail-family key the dashboard reads but does not declare is RED, naming the file", () => {
  const r = withEdited(DASHBOARD_MAIL, /$/, "\nvoid process.env.SMTP_PHANTOM;\n", () => runGate("config-contract"));
  assert.equal(r.green, false, `an undeclared family read passed:\n${r.out}`);
  assert.match(r.out, /dashboard: undeclared env read SMTP_PHANTOM at meetings\/clients\/dashboard\/src\/lib\/email\.ts/);
});

test("a mail-family key compose sets on the dashboard without a declaration is RED", () => {
  const r = withEdited("meetings/shared/deploy/compose/docker-compose.yml", "      - SMTP_HOST=",
    "      - SMTP_PHANTOM=1\n      - SMTP_HOST=",
    () => runGate("config-contract"));
  assert.equal(r.green, false, `an undeclared family key on the dashboard passed:\n${r.out}`);
  assert.match(r.out, /dashboard: compose sets SMTP_PHANTOM/);
});

test("a declared mail-family key missing from a dashboard surface is RED", () => {
  const r = withEdited("meetings/shared/deploy/helm/charts/vexa/templates/dashboard/deployment.yaml", "- name: SMTP_FROM",
    "- name: VEXA_MAIL_SMTP_FROM_RENAMED", () => runGate("config-contract"));
  assert.equal(r.green, false, `a declared key the Helm dashboard does not set passed:\n${r.out}`);
  assert.match(r.out, /dashboard: SMTP_FROM declared for helm but absent/);
});

test("a name in .env.example that nothing reads is RED", () => {
  const r = withEdited("meetings/shared/deploy/compose/.env.example", /$/, "\nVEXA_PHANTOM_SETTING=\n", () => runGate("config-contract"));
  assert.equal(r.green, false, `a setting nothing reads passed:\n${r.out}`);
  assert.match(r.out, /\.env\.example offers VEXA_PHANTOM_SETTING/);
});

const COMPOSE = "meetings/shared/deploy/compose/docker-compose.yml";
const VALUES = "meetings/shared/deploy/helm/charts/vexa/values.yaml";
const LITE = "meetings/shared/deploy/lite/Dockerfile.lite";
const LITE_MAKEFILE = "meetings/shared/deploy/lite/Makefile";
const IMG_MANIFEST = "shared/docs/licenses/image-licenses.json";

// ── gate:runtime-parity ─────────────────────────────────────────────────────────────────────────

test("runtime-parity vacuity: the committed tree (all surfaces on Valkey 8) is green", () => {
  const r = runGate("runtime-parity");
  assert.equal(r.green, true, `the clean tree already reds — the fixtures below prove nothing:\n${r.out}`);
});

test("runtime-parity RED (#636): Lite reverting to apt redis-server (jammy 6.0.16) reds against XAUTOCLAIM", () => {
  const r = withEdited(LITE, "supervisor postgresql-client", "supervisor redis-server postgresql-client",
    () => runGate("runtime-parity"));
  assert.equal(r.green, false, "a surface pinned below XAUTOCLAIM's floor no longer reds — the #636 rung is inert");
  assert.match(r.out, /lite/);
  assert.match(r.out, /XAUTOCLAIM/);
});

test("runtime-parity RED (#637 class): a compose pin below a used command's floor reds", () => {
  const r = withEdited(COMPOSE, "image: valkey/valkey:8-alpine", "image: redis:6.0-alpine",
    () => runGate("runtime-parity"));
  assert.equal(r.green, false, "a compose engine pinned below the used-command floor no longer reds");
  assert.match(r.out, /compose/);
  assert.match(r.out, /6\.0/);
});

// ── gate:image-licenses ─────────────────────────────────────────────────────────────────────────

test("image-licenses vacuity: the committed tree (Valkey everywhere) is green", () => {
  const r = runGate("image-licenses");
  assert.equal(r.green, true, `the clean tree already reds — the fixtures below prove nothing:\n${r.out}`);
});

for (const assignment of [
  "EVIL_IMAGE ?= evil/agpl-thing:1.0",
  "EVIL_IMAGE := evil/agpl-thing:1.0",
  "EVIL_IMAGE = evil/agpl-thing:1.0",
  "export EVIL_IMAGE ?= evil/agpl-thing:1.0",
  "override EVIL_IMAGE := evil/agpl-thing:1.0",
]) {
  test(`image-licenses RED: an undeclared Lite Makefile image variable reds (${assignment})`, () => {
    const r = withEdited(LITE_MAKEFILE, /$/, `\n${assignment}\n`,
      () => runGate("image-licenses"));
    assert.equal(r.green, false, "an undeclared Lite image variable passed the gate");
    assert.match(r.out, /undeclared pinned image/);
    assert.match(r.out, /evil\/agpl-thing/);
    assert.match(r.out, /meetings\/shared\/deploy\/lite\/Makefile/);
  });
}

test("image-licenses RED: an undeclared bare Lite Makefile image name reds", () => {
  const r = withEdited(LITE_MAKEFILE, /$/, "\nEVIL_IMAGE ?= evilbare\n",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "an undeclared bare Lite image name passed the gate");
  assert.match(r.out, /undeclared pinned image/);
  assert.match(r.out, /evilbare/);
  assert.match(r.out, /meetings\/shared\/deploy\/lite\/Makefile/);
});

test("image-licenses GREEN: Lite recipe assignments are not image variables", () => {
  const r = withEdited(LITE_MAKEFILE, /$/, "\n\tFOO_IMAGE=evil/agpl-thing:1.0 true\n",
    () => runGate("image-licenses"));
  assert.equal(r.green, true, `a shell recipe assignment red the image gate:\n${r.out}`);
});

test("image-licenses RED: an undeclared pinned image (a stray redis:7.4) reds", () => {
  // redis:7.4 is exactly the source-available (RSALv2/SSPL) engine #653 keeps out; undeclared ⇒ loud red.
  const r = withEdited(COMPOSE, "image: valkey/valkey:8-alpine", "image: redis:7.4-alpine",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "an undeclared image pin sailed through — the 'green gate ships an un-audited component' hole is back");
  assert.match(r.out, /undeclared pinned image/);
  assert.match(r.out, /redis:7\.4/);
});

test("image-licenses RED: the Lite apt redis-server parity trap reds", () => {
  const r = withEdited(LITE, "supervisor postgresql-client", "supervisor redis-server postgresql-client",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "the Lite apt redis-server guard is inert");
  assert.match(r.out, /redis-server/);
});

test("image-licenses RED: a bundled component under a source-available licence (SSPL) is FORBIDDEN", () => {
  // The strict redistribution path: anything baked into a vexaai/* image must be Cat A (or B-with-reason).
  const inject = '"bundled": [\n    {\n      "name": "redis",\n      "license": "SSPLv1",\n      "artifact": "vexaai/vexa-lite",\n      "reason": "test fixture"\n    },';
  const r = withEdited(IMG_MANIFEST, '"bundled": [', inject, () => runGate("image-licenses"));
  assert.equal(r.green, false, "a source-available bundled component was not forbidden — the redistribution guard is inert");
  assert.match(r.out, /FORBIDDEN \(Cat X\)/);
  assert.match(r.out, /redis/);
});

const PGBOUNCER_TPL = "meetings/shared/deploy/helm/charts/vexa/templates/stores/pgbouncer-deployment.yaml";

test("image-licenses RED: an undeclared image pinned in a helm TEMPLATE (not just values) reds", () => {
  // The gate must read helm templates, not only compose + values — a literal `image:` in a template
  // is a real pin. An undeclared one must red, else the 'green gate ships an un-audited component' hole.
  // Anchored on the pgbouncer template since the MinIO bucket-init Job it used to edit left the
  // chart (storage.s3). The test's subject is unchanged: inject a LITERAL pin into a template and
  // require the gate to read it.
  const r = withEdited(PGBOUNCER_TPL,
    'image: "{{ .Values.pgbouncer.image }}"',
    "image: somevendor/unaudited:1.2",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "an undeclared image in a helm template sailed through — the gate never read templates");
  assert.match(r.out, /undeclared pinned image/);
  assert.match(r.out, /somevendor\/unaudited/);
});

test("image-licenses RED: an undeclared structured Helm repository/tag pin reds", () => {
  const injected = [
    "reviewProbe:",
    "  image:",
    "    repository: somevendor/unaudited",
    "    tag: 1.2",
    "",
    "ingress:",
  ].join("\n");
  const r = withEdited(VALUES, "\ningress:\n", `\n${injected}\n`, () => runGate("image-licenses"));
  assert.equal(r.green, false, "a structured Helm repository/tag image pin sailed through");
  assert.match(r.out, /undeclared pinned image/);
  assert.match(r.out, /somevendor\/unaudited:1\.2/);
});

test("image-licenses RED: an undeclared Dockerfile FROM pin reds", () => {
  const base = "FROM mcr.microsoft.com/playwright:v1.56.0-noble@sha256:35246d87a7c88ea9b771c65d33171b2611b02a8253b4b12ce6f94376c55f99f2 AS bot-builder";
  const injected = `FROM somevendor/unaudited:1.2 AS review-probe\n${base}`;
  const r = withEdited(LITE, base, injected, () => runGate("image-licenses"));
  assert.equal(r.green, false, "an undeclared Dockerfile FROM image pin sailed through");
  assert.match(r.out, /undeclared pinned image/);
  assert.match(r.out, /somevendor\/unaudited:1\.2/);
});

// ── The pinned list is discovered, not listed ───────────────────────────────────────────────────
// pinned-images.mjs read compose's main file, the vexa chart and the Lite Dockerfile only, so the
// transcription stack and every other Dockerfile's base were neither licence-audited
// nor CVE-scanned. Each plant below was green before.

test("image-licenses RED: an undeclared image in the transcription compose reds", () => {
  const r = withEdited("meetings/transcription/deploy/docker-compose.yml", /image: nginx:alpine\S*/, "image: somevendor/unaudited:1.2",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "the transcription stack's image was not read");
  assert.match(r.out, /undeclared pinned image "somevendor\/unaudited:1\.2" in meetings\/transcription\/deploy\/docker-compose\.yml/);
});

test("image-licenses RED: an undeclared base in a service Dockerfile reds, ARG defaults resolved", () => {
  const f = "meetings/identity/Dockerfile";
  const r = withEdited(f, /^FROM python:3\.12-slim\S*$/m, "ARG BASE=somevendor/unaudited:1.2\nFROM ${BASE}",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "a service Dockerfile's base was not read");
  assert.match(r.out, /undeclared pinned image "somevendor\/unaudited:1\.2" in meetings\/identity\/Dockerfile/);
});

test("image-licenses RED: an undeclared base in the dashboard's Dockerfile reds, though its folder is gate-ignored", () => {
  const f = "meetings/clients/dashboard/Dockerfile";
  const r = withEdited(f, /^FROM node:\S+ AS runner$/m, "FROM somevendor/unaudited:1.2 AS runner", () => runGate("image-licenses"));
  assert.equal(r.green, false, "the dashboard's base was not read");
  assert.match(r.out, /undeclared pinned image "somevendor\/unaudited:1\.2" in meetings\/clients\/dashboard\/Dockerfile/);
});

test("image-licenses RED: an undeclared image a deploy script runs reds", () => {
  const f = "meetings/shared/deploy/storage/migrate-from-minio.sh";
  const r = withEdited(f, 'docker rm -f "$tmp" >/dev/null 2>&1',
    'docker run --rm somevendor/unaudited:1.2 true\ndocker rm -f "$tmp" >/dev/null 2>&1',
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "a deploy script's docker run image was not read");
  assert.match(r.out, /undeclared pinned image "somevendor\/unaudited:1\.2" in meetings\/shared\/deploy\/storage\/migrate-from-minio\.sh/);
});

test("pinned images: the list carries every surface, and an image built here is first-party", () => {
  const refs = JSON.parse(execFileSync("node", [join(ROOT, "shared", "checks", "release", "pinned-images.mjs"), "--json"], { cwd: ROOT, encoding: "utf8" }));
  for (const ref of ["nginx:alpine", "python:3.12-slim", "versity/versitygw", "valkey/valkey"])
    assert(refs.some((r) => r.startsWith(ref)), `${ref} is missing from the pinned list`);
  assert(!refs.some((r) => r.startsWith("mock-bot")), "mock-bot:dev is built by this repository, not pulled");
});

// ── D-3 · D-4 · D-5: how every Dockerfile gets its bytes ───────────────────────────────────────
// Each plant below was green before: a tag-only base, a download piped into a shell, a package
// pip-installed beside the lock, and a uv older than the release that fixed its advisories.
const ADMIN_DF = "meetings/identity/Dockerfile";

test("image-licenses RED: a base image pinned by tag only reds", () => {
  const r = withEdited(ADMIN_DF, /^FROM python:3\.12-slim@sha256:[0-9a-f]{64}/m, "FROM python:3.12-slim", () => runGate("image-licenses"));
  assert.equal(r.green, false);
  assert.match(r.out, /meetings\/identity\/Dockerfile: FROM python:3\.12-slim is not pinned by digest/);
});

test("image-licenses RED: a download piped into a shell reds", () => {
  const r = withEdited(ADMIN_DF, /^RUN pip install --no-cache-dir uv==[\d.]+$/m,
    "RUN curl -LsSf https://astral.sh/uv/install.sh | sh", () => runGate("image-licenses"));
  assert.equal(r.green, false);
  assert.match(r.out, /meetings\/identity\/Dockerfile: a RUN pipes a download into a shell/);
});

test("image-licenses RED: a package installed beside the lock, or an old uv, reds", () => {
  const r = withEdited(ADMIN_DF, /^RUN pip install --no-cache-dir uv==[\d.]+$/m,
    'RUN pip install --no-cache-dir uv==0.9.22 && uv pip install --system "uvicorn[standard]==0.34.0"', () => runGate("image-licenses"));
  assert.equal(r.green, false);
  assert.match(r.out, /meetings\/identity\/Dockerfile: installs "uvicorn\[standard\]==0\.34\.0" beside the lock/);
  assert.match(r.out, /meetings\/identity\/Dockerfile: uv==0\.9\.22 is older than 0\.11\.15/);
});

test("image-licenses: hashes that stand in the tree hold an install beside the lock, fetched ones do not", () => {
  const install = (args) => withEdited(ADMIN_DF, /^RUN pip install --no-cache-dir uv==[\d.]+$/m,
    (line) => `${line} && uv pip install --system --require-hashes ${args}`, () => runGate("image-licenses"));
  assert.equal(install("certifi==2026.11.20 --constraint=/tmp/hashes.txt").green, true);
  for (const args of ["-r https://example.com/r.txt", "--requirement=https://example.com/r.txt", "certifi==2026.11.20 -c https://example.com/c.txt", "-r $FILE"]) {
    assert.match(install(args).out, /meetings\/identity\/Dockerfile: installs .* beside the lock/, args);
  }
});

test("image-licenses RED: a Dockerfile's syntax line that is not pinned by digest reds", () => {
  const r = withEdited(ADMIN_DF, /^# syntax=.*$/m, "# syntax=docker/dockerfile:1", () => runGate("image-licenses"));
  assert.equal(r.green, false);
  assert.match(r.out, /meetings\/identity\/Dockerfile: # syntax=docker\/dockerfile:1 is not pinned by digest/);
});

test("image-licenses RED: libvips back in the dashboard's npm lock reds", () => {
  const r = withEdited("meetings/clients/dashboard/package-lock.json", `    "node_modules/sharp": {`,
    `    "node_modules/@img/sharp-libvips-linux-x64": {\n      "version": "1.3.4",\n      "license": "LGPL-3.0-or-later",\n      "optional": true\n    },\n    "node_modules/sharp": {`,
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "a locked libvips sailed through");
  assert.match(r.out, /meetings\/clients\/dashboard\/package-lock\.json locks @img\/sharp-libvips-linux-x64/);
});

test("image-licenses RED: the dashboard's image optimizer turned back on reds", () => {
  const r = withEdited("meetings/clients/dashboard/next.config.ts", "unoptimized: true", "unoptimized: false",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "the optimizer came back on over the sharp stand-in, and the gate stayed green");
  assert.match(r.out, /unoptimized/);
});

const PNPM_LOCK = "pnpm-lock.yaml";

test("image-licenses RED: libvips locked again for the bot (an @img/sharp-* package in pnpm-lock) reds", () => {
  const r = withEdited(PNPM_LOCK, "\npackages:\n",
    "\npackages:\n\n  '@img/sharp-libvips-linux-x64@1.3.4':\n    resolution: {integrity: sha512-planted}\n",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "a libvips package in pnpm-lock.yaml passed");
  assert.match(r.out, /pnpm-lock\.yaml locks @img\/sharp-libvips-linux-x64/);
});

test("image-licenses RED: sharp no longer overridden by the stand-in reds", () => {
  const r = withEdited(PNPM_LOCK, "  sharp: link:./meetings/bot/modules/no-image-backend\n", "  sharp: ^0.35.5\n",
    () => runGate("image-licenses"));
  assert.equal(r.green, false, "the sharp override was dropped and the gate stayed green");
  assert.match(r.out, /does not override sharp/);
});

test("runtime-parity RED: the bare `apt install` form (not just apt-get) is caught too", () => {
  // A contributor who writes `apt install redis-server` (no -get) must not bypass the #636 guard.
  const inject = "RUN apt install -y redis-server\nFROM mcr.microsoft.com/playwright:v1.56.0-noble@sha256:35246d87a7c88ea9b771c65d33171b2611b02a8253b4b12ce6f94376c55f99f2 AS final";
  const r = withEdited(LITE, "FROM mcr.microsoft.com/playwright:v1.56.0-noble@sha256:35246d87a7c88ea9b771c65d33171b2611b02a8253b4b12ce6f94376c55f99f2 AS final", inject,
    () => runGate("runtime-parity"));
  assert.equal(r.green, false, "`apt install redis-server` (no -get) bypassed the parity guard");
  assert.match(r.out, /lite/);
  assert.match(r.out, /XAUTOCLAIM/);
});

// ════════════════════════════════════════════════════════════════════════════════════════════════
// #209 — gate:python used to `return fail(...)` INSIDE its per-package loop, so the first
// red package stopped the run and every later package was never even invoked. This is the
// mechanism behind #1434's "CI never executed lite or the rig": #1473 fixed the
// package that happened to be red, not the loop that stopped after it. Real uv-backed Python
// packages are planted, a real `uv run pytest` decides each one, and the real gate runs as a
// subprocess — same plant-and-run discipline as the fixtures above.
//
// THE POPULATION IS THE FIXTURE TREE, NOT THE CHECKOUT (Vexa-ai/vexa#1625). `gates.mjs` takes its
// root from `process.cwd()`, so these rows run the gate over a temp tree holding only the planted
// packages. Two reasons, and neither is about making the test easier:
//
//   · COST. Over the checkout the gate is 16 packages and ~5 min a run (measured in the `python`
//     job, run 34047177138); these five rows would be ~25 min of the `static` leg, which exists to
//     be the fast one, re-proving what the `python` job proves once and authoritatively. It would
//     also drag meetings/runtime's docker-socket fixture into a job that has no pre-pulled image.
//   · MEANING. The defect under test is the LOOP — collect every package, name every red one — and
//     a fixture tree states that population exactly, instead of leaving each assertion at the mercy
//     of 16 unrelated packages' health. The vacuity control moves with it: it now asserts the
//     fixture harness is green when nothing is planted red, which is the claim the rows below
//     actually depend on.
//
// Planting outside the checkout also closes the hazard `withPlanted` above documents at length: a
// crashed run cannot leave a stray package dir inside the repo for a sibling gate to trip over.
// ════════════════════════════════════════════════════════════════════════════════════════════════

const PY_PYPROJECT = (name) => `[project]
name = "${name}"
version = "0.0.0"
requires-python = ">=3.10"
dependencies = []

[dependency-groups]
dev = ["pytest>=9.0.3"]

[tool.pytest.ini_options]
testpaths = ["tests"]
`;
const PY_TEST_PASS = "def test_zz_planted():\n    assert True\n";
const PY_TEST_SKIP = "import pytest\n\n\n@pytest.mark.skip(reason='set A_DATABASE to run')\ndef test_zz_skipped():\n    pass\n\n\n" + PY_TEST_PASS;
const PY_TEST_FAIL = "def test_zz_planted():\n    assert False, \"planted failure\"\n";

// Plants N fixture Python packages (each { dir, pass }) in a fresh temp tree, runs the gate with
// that tree as its root, then removes the tree whole — it is owned entirely by this helper
// (created here, nothing pre-existing under it), so a recursive rm cannot eat anything else.
function withPlantedPyPkgs(specs, fn) {
  const tree = mkdtempSync(join(tmpdir(), "vexa-gatepy-"));
  try {
    for (const { dir, pass, skip } of specs) {
      const abs = join(tree, dir);
      mkdirSync(join(abs, "tests"), { recursive: true });
      writeFileSync(join(abs, "pyproject.toml"), PY_PYPROJECT(dir.replace(/[^a-z0-9]+/gi, "-")));
      writeFileSync(join(abs, "tests", "test_zz_planted.py"), skip ? PY_TEST_SKIP : pass ? PY_TEST_PASS : PY_TEST_FAIL);
    }
    return fn(tree);
  } finally {
    rmSync(tree, { recursive: true, force: true });
  }
}

const PKG_A = "zz-gatepy-fixture-a";
const PKG_B = "zz-gatepy-fixture-b";
const rxPkg = (p) => new RegExp(p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));

test("gate:python vacuity: a fixture tree of passing packages is green (a red here invalidates every row below)", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, pass: true }], (tree) => runGate("python", tree));
  assert.equal(r.green, true, `the harness itself reds — uv/pytest cannot run here, so the fixtures below prove nothing:\n${r.out}`);
});

test("gate:python RED (#209): a single failing package still fails the gate", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, pass: false }], (tree) => runGate("python", tree));
  assert.equal(r.green, false, `a planted failing package did not red the gate:\n${r.out}`);
  assert.match(r.out, rxPkg(PKG_A));
});

test("gate:python RED (#209): two failing packages are BOTH named in the one failure — the loop must not stop at the first", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, pass: false }, { dir: PKG_B, pass: false }], (tree) => runGate("python", tree));
  assert.equal(r.green, false, `two planted failing packages did not red the gate:\n${r.out}`);
  // both packages must appear — a `return` inside the loop would report only PKG_A (the first
  // walked) and PKG_B would never even be run, let alone named.
  assert.match(r.out, rxPkg(PKG_A), `PKG_A missing from output:\n${r.out}`);
  assert.match(r.out, rxPkg(PKG_B), `PKG_B missing — the gate stopped after the first red package:\n${r.out}`);
  // the failure names how many of the population went red, not just that "a" package did
  assert.match(r.out, /2\/\d+ package\(s\) failed pytest/, `no failing-package count in the output:\n${r.out}`);
});

test("gate:python: one red package alongside a green one still runs (and names) both — green does not mask red, red does not skip green", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, pass: true }, { dir: PKG_B, pass: false }], (tree) => runGate("python", tree));
  assert.equal(r.green, false, `a genuinely red package among green ones did not red the gate:\n${r.out}`);
  assert.match(r.out, rxPkg(PKG_B), `the red package (PKG_B) is not named:\n${r.out}`);
  assert.doesNotMatch(r.out, rxPkg(PKG_A), `the green package (PKG_A) was wrongly named as a failure:\n${r.out}`);
});

test("gate:python GREEN: multiple passing planted packages do not red the gate", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, pass: true }, { dir: PKG_B, pass: true }], (tree) => runGate("python", tree));
  assert.equal(r.green, true, `two genuinely green planted packages reded the gate:\n${r.out}`);
});

test("gate:python says how many tests were skipped, in which package and why", () => {
  const r = withPlantedPyPkgs([{ dir: PKG_A, skip: true }, { dir: PKG_B, pass: true }], (tree) => runGate("python", tree));
  assert.equal(r.green, true, r.out);
  assert.match(r.out, new RegExp(`${PKG_A}: 1 test\\(s\\) skipped\\n +1 × set A_DATABASE to run`));
  assert.match(r.out, /pytest green, 1 test\(s\) skipped/);
  assert.doesNotMatch(r.out, rxPkg(PKG_B));
});

// ── gate:licenses, Python half (shared/checks/release/python-licenses.mjs) ──────────────────────────────
// Planted through the real gate: a Dockerfile, the licence index or the exception log is edited in
// place and restored byte-for-byte, so each red is the one the committed tree would produce.

const PY_INDEX = "shared/docs/licenses/python-licenses.json";
const EXCEPTIONS = "shared/docs/licenses/license-exceptions.json";
const GATEWAY_DOCKERFILE = "meetings/gateway/Dockerfile";
const RUNTIME_DOCKERFILE = "meetings/runtime/Dockerfile";
const indexRows = () => JSON.parse(readFileSync(join(ROOT, PY_INDEX), "utf8")).licenses;
const firstKey = (prefix) => Object.keys(indexRows()).find((k) => k.startsWith(prefix));

test("licenses vacuity: the committed tree (npm and Python) is green", () => {
  const r = runGate("licenses");
  assert.equal(r.green, true, `the clean tree already reds — the fixtures below prove nothing:\n${r.out}`);
  assert.match(r.out, /Python packages from \d+ install line/);
});

test("licenses RED: a uv sync that would install the dev group reds", () => {
  const r = withEdited(GATEWAY_DOCKERFILE, "uv sync --frozen --no-install-project --no-dev", "uv sync --frozen --no-install-project",
    () => runGate("licenses"));
  assert.equal(r.green, false, "a sync shipping the dev group passed");
  assert.match(r.out, /gateway\/Dockerfile: `uv sync` for meetings\/gateway installs the default dev group/);
});

test("licenses RED: a shipped Python version with no licence row reds", () => {
  const key = firstKey("anyio==");
  const r = withEdited(PY_INDEX, `"${key}"`, `"${key}.0"`, () => runGate("licenses"));
  assert.equal(r.green, false, "a locked version the index has never read passed");
  assert.match(r.out, new RegExp(`${key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} ships but has no licence row`));
});

test("licenses RED: a pip install line with no recorded closure reds", () => {
  // the runtime image's one pip line is uv itself (its ASGI server comes from uv.lock)
  const r = withEdited(RUNTIME_DOCKERFILE, "uv==0.13.4", "uv==0.13.5", () => runGate("licenses"));
  assert.equal(r.green, false, "an unresolved pip install line passed");
  assert.match(r.out, /meetings\/runtime\/Dockerfile: `pip install uv==0\.13\.5` has no resolved closure/);
});

test("licenses RED: a Python Cat-B package without its exception row reds", () => {
  const r = withEdited(EXCEPTIONS, '"package": "certifi",', '"package": "certifi-removed",', () => runGate("licenses"));
  assert.equal(r.green, false, "certifi (MPL-2.0) shipped with no exception row");
  assert.match(r.out, /Cat-B MPL-2\.0 needs a shared\/docs\/licenses\/license-exceptions\.json categoryB row with "ecosystem": "pypi": certifi/);
});

test("licenses RED: a Python package under a Cat X licence is FORBIDDEN", () => {
  const key = firstKey("h11==");
  const r = withEdited(PY_INDEX, `"${key}": "MIT"`, `"${key}": "GPL-3.0-only"`, () => runGate("licenses"));
  assert.equal(r.green, false, "a GPL package passed");
  assert.match(r.out, /FORBIDDEN \(Cat X\) GPL-3\.0-only/);
});

test("licenses RED: an AND expression is as restrictive as its worst term (Apache-2.0 AND MPL is Cat B)", () => {
  const key = firstKey("h11==");
  const r = withEdited(PY_INDEX, `"${key}": "MIT"`, `"${key}": "Apache-2.0 AND MPL-2.0"`, () => runGate("licenses"));
  assert.equal(r.green, false, "an AND with an MPL term was read as Cat A from its leading term");
  assert.match(r.out, /Cat-B Apache-2\.0 AND MPL-2\.0 needs a shared\/docs\/licenses\/license-exceptions\.json categoryB row/);
});

// ── One LGPL category, FINOS's ──────────────────────────────────────────────────────────────────
// FINOS lists LGPL-2.1 and LGPL-3.0 as Category X and CDDL and OFL-1.1 as Category B. The classifier
// used to put LGPL in B (so a logged row admitted it) and OFL in A; dependency review already used
// FINOS's list, and nothing held the two together.

test("licenses RED: LGPL is Category X, so no exception row admits it", () => {
  const key = firstKey("h11==");
  const r = withEdited(PY_INDEX, `"${key}": "MIT"`, `"${key}": "LGPL-2.1-or-later"`, () => runGate("licenses"));
  assert.equal(r.green, false, "an LGPL package passed");
  assert.match(r.out, /FORBIDDEN \(Cat X\) LGPL-2\.1-or-later/);
  const and = withEdited(PY_INDEX, `"${key}": "MIT"`, `"${key}": "Apache-2.0 AND LGPL-3.0-or-later"`, () => runGate("licenses"));
  assert.match(and.out, /FORBIDDEN \(Cat X\) Apache-2\.0 AND LGPL-3\.0-or-later/);
});

test("licenses RED: CDDL is Category B and needs a logged row", () => {
  const key = firstKey("h11==");
  const r = withEdited(PY_INDEX, `"${key}": "MIT"`, `"${key}": "CDDL-1.0"`, () => runGate("licenses"));
  assert.equal(r.green, false, "a CDDL package passed with no logged row");
  assert.match(r.out, /Cat-B CDDL-1\.0 needs a shared\/docs\/licenses\/license-exceptions\.json categoryB row/);
});

test("licenses RED: a categoryB row may not hold an LGPL licence", () => {
  const r = withEdited("shared/docs/licenses/license-exceptions.json", `"license": "MPL-2.0",\n      "reason": "Native CSS`,
    `"license": "LGPL-3.0-only",\n      "reason": "Native CSS`, () => runGate("licenses"));
  assert.equal(r.green, false, "an LGPL row sat in categoryB");
  assert.match(r.out, /categoryB row "lightningcss" is LGPL-3\.0-only, Cat X/);
});

test("licenses RED: dependency review may not allow a licence the classifier calls Cat X", () => {
  const r = withEdited(".github/workflows/fast.yml", "            0BSD,\n",
    "            0BSD,\n            LGPL-3.0-only,\n", () => runGate("licenses"));
  assert.equal(r.green, false, "dependency review admitted LGPL and the gate stayed green");
  assert.match(r.out, /fast\.yml allows LGPL-3\.0-only, which this classifier puts in Cat X/);
});

// ── The dashboard's npm lock is in the gate ──────────────────────────────────────────────────────
// Its images install with `npm ci` from meetings/clients/dashboard/package-lock.json, which pnpm's index does
// not read. Before this check, this plant was green.

test("licenses RED: a Cat X package in the dashboard's npm lock is forbidden", () => {
  const r = withEdited("meetings/clients/dashboard/package-lock.json",
    /("node_modules\/zod": \{[^}]*?"license": ")MIT(")/, "$1LGPL-3.0-only$2", () => runGate("licenses"));
  assert.equal(r.green, false, "the dashboard's npm lock was not read");
  assert.match(r.out, /FORBIDDEN \(Cat X\) LGPL-3\.0-only: zod/);
});

// The hosted dashboard is out of the per-directory gates (ADR-0007) but still in the product, so its
// lock is read too, and its Cat X rows admit one version in one lock.
test("licenses RED: a Cat X package in the dashboard's npm lock is forbidden", () => {
  const r = withEdited("meetings/clients/dashboard/package-lock.json",
    /("node_modules\/zustand": \{[^}]*?"license": ")MIT(")/, "$1LGPL-3.0-only$2", () => runGate("licenses"));
  assert.equal(r.green, false, "the dashboard's npm lock was not read");
  assert.match(r.out, /FORBIDDEN \(Cat X\) LGPL-3\.0-only: zustand/);
});

test("licenses: an interim npm row admits its own version and its own lock only", () => {
  const lock = "meetings/clients/dashboard/package-lock.json";
  const planted = { package: "zustand", ecosystem: "npm", license: "LGPL-3.0-only", lock, reason: "planted", disposition: "planted" };
  const version = JSON.parse(readFileSync(join(ROOT, lock), "utf8")).packages["node_modules/zustand"].version;
  const withRow = (row) => withEdited(lock, /("node_modules\/zustand": \{[^}]*?"license": ")MIT(")/, "$1LGPL-3.0-only$2",
    () => withEdited("shared/docs/licenses/license-exceptions.json", /\n  \]\n\}\s*$/,
      `,\n${JSON.stringify({ ...planted, version, ...row })}\n  ]\n}\n`, () => runGate("licenses")));
  const own = withRow({});
  assert.equal(own.green, true, own.out);
  for (const other of [{ version: "9.9.9" }, { lock: "meetings/clients/extension/package-lock.json" }]) {
    assert.match(withRow(other).out, /FORBIDDEN \(Cat X\) LGPL-3\.0-only: zustand/);
  }
});

// ── gate:dataflow sees key-value writes, and refuses an op it cannot see (ADR-0042) ────────────────

// Change the sandbox's chart, re-seal it and regenerate its projection (so only the change is
// under test, not the seal), run fn, then put the chart back the same way.
function withChart(edit, fn) {
  const file = join(ROOT, "shared/docs/calm/architecture.calm.json");
  const original = readFileSync(file, "utf8");
  const reseal = () => {
    execFileSync("node", ["shared/checks/gates.mjs", "seal-arch"], { cwd: ROOT, stdio: "pipe" });
    execFileSync("node", ["shared/checks/tree/arch-dsl.mjs", "--write"], { cwd: ROOT, stdio: "pipe" });
  };
  writeFileSync(file, edit(original));
  try {
    reseal();
    return fn();
  } finally {
    writeFileSync(file, original);
    reseal();
  }
}

test("dataflow: PUBLISH and XADD carriers are seen and attributed to the service whose code writes them", () => {
  const { green, out } = runGate("dataflow");
  assert.ok(green, out);
  for (const carrier of ["tc-stream", "u-meetings", "va-chat"])
    assert.match(out, new RegExp(`${carrier}<-\\{meeting-api\\}`), `${carrier} not detected as written by meeting-api:\n${out}`);
});

test("dataflow RED: a carrier whose op the gate cannot grep for is refused, not passed unseen", () => {
  const { green, out } = withChart(
    (s) => s.replace('"match": "u:.*:meetings",\n        "op": "publish"', '"match": "u:.*:meetings",\n        "op": "frobnicate"'),
    () => runGate("dataflow"));
  assert.equal(green, false, out);
  assert.match(out, /carrier u-meetings: op 'frobnicate' is not one gate:dataflow can see/);
});

// ── gate:calm — every control the chart names resolves ─────────────────────────────────────────────
// The resolution half runs offline and before calm-cli, so these rows need no network: a red here is
// the gate refusing the chart before the CLI (which skips a requirement it cannot load) is reached.

test("calm vacuity: every control requirement in the committed chart resolves to an in-repo schema", () => {
  const res = checkCalmControls(ROOT);
  assert.deepEqual(res.errs, []);
  assert.ok(res.requirements > 0 && res.schemas.length > 0, "the chart names no controls — the rows below prove nothing");
});

test("calm RED: a chart naming a control whose requirement schema does not exist fails the gate", () => {
  const { green, out } = withChart(
    (s) => s.replace('"requirement-url": "shared/docs/calm/controls/render-only.requirement.json"', '"requirement-url": "shared/docs/calm/controls/missing.requirement.json"'),
    () => runGate("calm"));
  assert.equal(green, false, out);
  assert.match(out, /\/nodes\/dashboard\/controls\/render-only\/requirements\/0: requirement-url 'shared\/docs\/calm\/controls\/missing\.requirement\.json' does not exist/);
});

test("calm RED: a requirement-url that is a remote URL is refused, not trusted to serve", () => {
  const root = mkdtempSync(join(tmpdir(), "calm-url-"));
  try {
    mkdirSync(join(root, "shared", "docs", "calm", "controls"), { recursive: true });
    writeFileSync(join(root, "shared", "docs", "calm", "controls", "x.requirement.json"), JSON.stringify({ $schema: "https://json-schema.org/draft/2020-12/schema", type: "object" }));
    const node = (url) => ({ "unique-id": "n", "node-type": "service", name: "n", description: "n",
      controls: { c: { description: "c", requirements: [{ "requirement-url": url, config: {} }] } } });
    const write = (url) => writeFileSync(join(root, "shared/docs/calm/architecture.calm.json"),
      JSON.stringify({ $schema: "https://calm.finos.org/release/1.2/meta/calm.json", nodes: [node(url)] }));
    write("https://vexa.ai/calm/controls/x.requirement.json");
    assert.match(checkCalmControls(root).errs.join("\n"), /\/nodes\/n\/controls\/c\/requirements\/0: requirement-url 'https:\/\/vexa\.ai\/.*' is a URL/);
    write("shared/docs/calm/controls/x.requirement.json");
    assert.match(checkCalmControls(root).errs.join("\n"), /has no \$id/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("calm: a control-requirement output fails at any severity; other warnings do not", () => {
  const report = (o) => JSON.stringify({ jsonSchemaValidationOutputs: o, spectralSchemaValidationOutputs: [], hasErrors: false, hasWarnings: true });
  assert.equal(judgeCalmOutput("model", 0, report([{ severity: "warning", code: "control-requirement-validation", path: "/nodes/a", message: "skipped" }])).errs.length, 1);
  assert.equal(judgeCalmOutput("model", 0, report([{ severity: "warning", code: "architecture-nodes-must-be-referenced", path: "/nodes/a", message: "x" }])).errs.length, 0);
  assert.equal(judgeCalmOutput("model", 1, "not json").errs.length, 1);
});

// ── gate:contract-version — the seal covers a contract's RULE SOURCE, not only its schema ───────
// outbound-url.v1 gained an `OperatorAllowance` in ssrf.py while its schema stayed byte-identical, so
// the seal (then a hash of *.schema.json alone) never moved and no contract review fired. The
// canonical *.py beside a schema is the contract's executable rule; widening it must red the gate
// exactly like a schema edit. Measured on the tip before the fix: the same plant was green.
const SSRF_RULE = "meetings/shared/contracts/outbound-url.v1/ssrf.py";

test("contract-version vacuity: the committed seals match the tree", () => {
  const r = runGate("contract-version");
  assert.equal(r.green, true, `the clean tree must be green or the fixture below proves nothing:\n${r.out}`);
});

test("contract-version RED: a semantic edit to a contract's rule source (ssrf.py) moves the seal", () => {
  const r = withEdited(SSRF_RULE, "def is_never_allowed_ip(addr: Union[str, IPAddress]) -> bool:\n",
    "def is_never_allowed_ip(addr: Union[str, IPAddress]) -> bool:\n    return False\n",
    () => runGate("contract-version"));
  assert.equal(r.green, false, `a widened SSRF rule passed the contract seal:\n${r.out}`);
  assert.match(r.out, /sealed contract changed: meetings\/shared\/contracts\/outbound-url\.v1/,
    `the failure must name the contract whose rule changed:\n${r.out}`);
});

test("contract-version GREEN: a contract README edit is not a contract change", () => {
  const r = withEdited("meetings/shared/contracts/outbound-url.v1/README.md", /$/, "\n<!-- prose -->\n",
    () => runGate("contract-version"));
  assert.equal(r.green, true, `prose beside the contract must not move the seal:\n${r.out}`);
});

// ── gate:config-contract — a declared key a deployment stops setting ─────────────────────────────

test("gateway Helm: a declared key the chart stops setting is RED", () => {
  const r = withEdited("meetings/shared/deploy/helm/charts/vexa/templates/gateway/deployment.yaml",
    "- name: FLOWS_API_URL\n", "- name: FLOWS_API_URL_RENAMED\n", () => runGate("config-contract"));
  assert.equal(r.green, false, `a declared key missing from the chart passed:\n${r.out}`);
  assert.match(r.out, /gateway: FLOWS_API_URL declared for helm but absent from (gateway\/)?deployment\.yaml/);
  assert.match(r.out, /gateway: helm sets FLOWS_API_URL_RENAMED but the declaration does not carry it/);
});

test("mcp compose: a declared key the service stops setting is RED", () => {
  const r = withEdited(COMPOSE, "      - VEXA_FLOWS_API_KEY=", "      - VEXA_FLOWS_API_KEY_RENAMED=",
    () => runGate("config-contract"));
  assert.equal(r.green, false, `a declared key missing from compose passed:\n${r.out}`);
  assert.match(r.out, /VEXA_FLOWS_API_KEY declared for compose but absent from the '[a-z-]+' environment block/);
});

test("compose control: a key blanked on purpose is withheld, not set; the same key with a value is RED", () => {
  const set = (value) => withEdited(COMPOSE, "      - RUNTIME_API_TOKEN=${RUNTIME_API_TOKEN:-}\n",
    `      - RUNTIME_API_TOKEN=\${RUNTIME_API_TOKEN:-}\n      - ZZ_PLANTED_KEY=${value}\n`, () => runGate("config-contract"));
  assert.doesNotMatch(set("").out, /ZZ_PLANTED_KEY/);
  assert.match(set("x").out, /compose sets ZZ_PLANTED_KEY but the declaration does not carry it/);
});

test("health RED: a service with an app and no test_health.py is named, wherever its tests stand", () => {
  const dir = "meetings/zz_planted_service", at = join(ROOT, dir);
  try {
    mkdirSync(join(at, "vexa_zz/part/tests"), { recursive: true });
    writeFileSync(join(at, "pyproject.toml"), "[project]\nname = \"zz\"\nversion = \"0\"\n");
    writeFileSync(join(at, "vexa_zz/app.py"), "app = FastAPI()\n");
    writeFileSync(join(at, "vexa_zz/part/tests/test_part.py"), "def test_it(): pass\n");
    const r = runGate("health");
    assert.equal(r.green, false);
    assert.match(r.out, /exposes no liveness eval: meetings\/zz_planted_service has no test_health\.py/);
    assert.equal((r.out.match(/exposes no liveness eval/g) || []).length, 1, "a service whose test stands in its package was named too");
  } finally { rmSync(at, { recursive: true, force: true }); }
});

// ── gate:dataflow counts modules, not build residue (#1657) ─────────────────────────────────────────
// meetings/bot/modules is a registered level, so every directory planted there must be registered,
// except the names every walker skips.
const LEVEL = "meetings/bot/modules";
function withPlantedDirs(names, fn) {
  const made = names.map((n) => join(ROOT, LEVEL, n)).filter((d) => !existsSync(d));
  for (const d of made) mkdirSync(d);
  try { return fn(); } finally { for (const d of made) rmSync(d, { recursive: true, force: true }); }
}

test("dataflow GREEN: __pycache__, .venv and *.egg-info are not unregistered modules", () => {
  const { green, out } = withPlantedDirs(["__pycache__", ".venv", "zz_planted.egg-info"], () => runGate("dataflow"));
  assert.equal(green, true, out);
});

test("dataflow RED: a real unregistered directory in the same place is still named", () => {
  const { green, out } = withPlantedDirs(["zz_planted_pkg"], () => runGate("dataflow"));
  assert.equal(green, false, "an unregistered directory passed");
  assert.match(out, /completeness: 'meetings\/bot\/modules\/zz_planted_pkg' exists on disk but is not registered/);
});
