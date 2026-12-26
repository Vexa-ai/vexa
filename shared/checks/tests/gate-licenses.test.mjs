// gate:licenses reads `pnpm licenses list --json` and judges each licence's package list
// (Vexa-ai/vexa#1906). When pnpm cannot read the dependency tree it prints an error object, and an
// entry that is not a package list used to crash the gate on `pkgs.map is not a function`. These
// cases run the shipped gate as a subprocess (it is a CLI with no exports) with a fake `pnpm` first on
// PATH, in a minimal tree, and pin both halves: a malformed or error report is a readable failure with
// the `pnpm install` hint, and a well-formed report is judged exactly as before.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, chmodSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "./test-tree.mjs";

guardTree();

const GATES = join(dirname(fileURLToPath(import.meta.url)), "..", "gates.mjs");

// Run `node shared/checks/gates.mjs licenses` with a fake pnpm that prints `stdout` and exits `code`.
// The working tree is a minimal git repo with an empty Python licence index, so only the npm half
// has anything to judge: no lockfiles, no Dockerfiles, no license-exceptions.json.
function runGate(stdout, code = 0) {
  const dir = mkdtempSync(join(tmpdir(), "gate-licenses-"));
  try {
    const bin = join(dir, "bin");
    const cwd = join(dir, "tree");
    mkdirSync(bin);
    mkdirSync(cwd);
    writeFileSync(join(dir, "report.json"), stdout);
    const pnpm = join(bin, "pnpm");
    writeFileSync(pnpm, `#!/bin/sh\ncat '${join(dir, "report.json")}'\nexit ${code}\n`);
    chmodSync(pnpm, 0o755);
    mkdirSync(join(cwd, "shared/docs/licenses"), { recursive: true });
    writeFileSync(join(cwd, "shared/docs/licenses/python-licenses.json"), JSON.stringify({ licenses: {} }));
    spawnSync("git", ["init", "-q"], { cwd });
    const r = spawnSync(process.execPath, [GATES, "licenses"], {
      cwd,
      env: { ...process.env, PATH: `${bin}:${process.env.PATH}` },
      encoding: "utf8",
    });
    return { status: r.status, out: `${r.stdout}\n${r.stderr}` };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

const PNPM_ERROR = JSON.stringify({
  error: {
    code: "ERR_PNPM_MISSING_PACKAGE_INDEX_FILE",
    message: "Failed to find package index file for vitest@4.1.9 please consider running pnpm install",
  },
});

test("licenses: pnpm error object → readable refusal with pnpm's own message, no TypeError", () => {
  const { status, out } = runGate(PNPM_ERROR, 1);
  assert.equal(status, 1, out);
  assert.match(out, /✗ .*ERR_PNPM_MISSING_PACKAGE_INDEX_FILE/, out);
  assert.match(out, /Failed to find package index file for vitest@4\.1\.9/, out);
  assert.match(out, /run `pnpm install` first/, out);
  assert.doesNotMatch(out, /TypeError/, out);
});

test("licenses: a licence entry that is not a package list fails by name, no TypeError", () => {
  const { status, out } = runGate(JSON.stringify({ MIT: [{ name: "a" }], Weird: { x: 1 } }));
  assert.equal(status, 1, out);
  assert.match(out, /✗ licence entry "Weird" .*not a package list/, out);
  assert.match(out, /run `pnpm install` first/, out);
  assert.doesNotMatch(out, /TypeError/, out);
});

test("licenses: a report that is not an object (array, null) fails as an unexpected shape", () => {
  for (const report of ["[]", "null", "42"]) {
    const { status, out } = runGate(report);
    assert.equal(status, 1, `${report}: ${out}`);
    assert.match(out, /✗ `pnpm licenses list --json` failed: unexpected output shape — run `pnpm install` first/, `${report}: ${out}`);
    assert.doesNotMatch(out, /TypeError/, `${report}: ${out}`);
  }
});

test("licenses: a clean report is green with the same count", () => {
  const { status, out } = runGate(JSON.stringify({ MIT: [{ name: "a" }, { name: "b" }], ISC: [{ name: "c" }] }));
  assert.equal(status, 0, out);
  assert.match(out, /✓ gate:licenses — 3 npm deps OSS-clean/, out);
});

test("licenses: a Cat X report gets the same FORBIDDEN verdict", () => {
  const { status, out } = runGate(JSON.stringify({ "GPL-3.0": [{ name: "g" }] }));
  assert.equal(status, 1, out);
  assert.match(out, /✗ FORBIDDEN \(Cat X\) GPL-3\.0: g — replace this dependency/, out);
});

test("licenses: a pnpm that fails and prints nothing is a failure, and one that succeeds with nothing to list is not", () => {
  const { status, out } = runGate("", 1);
  assert.equal(status, 1, out);
  assert.match(out, /✗ `pnpm licenses list --json` failed and reported nothing .*run `pnpm install` first/s, out);
  assert.equal(runGate("", 0).status, 0);
});

// gate:image-licenses in a minimal tree: nothing pinned, one bundled component declared by hand.
function runImageGate(license) {
  const dir = mkdtempSync(join(tmpdir(), "gate-image-licenses-"));
  try {
    mkdirSync(join(dir, "shared/docs/licenses"), { recursive: true });
    writeFileSync(join(dir, "shared/docs/licenses/image-licenses.json"),
      JSON.stringify({ images: [], bundled: [{ name: "voice-model", license, artifact: "vexaai/vexa-bot" }] }));
    spawnSync("git", ["init", "-q"], { cwd: dir });
    const r = spawnSync(process.execPath, [GATES, "image-licenses"], { cwd: dir, encoding: "utf8" });
    return { status: r.status, out: `${r.stdout}\n${r.stderr}` };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test("image-licenses: a non-commercial or no-derivatives Creative Commons licence is forbidden", () => {
  for (const lic of ["CC-BY-NC-SA-4.0", "CC-BY-NC-4.0", "CC-BY-ND-4.0", "CC-BY-NC-ND-3.0"]) {
    const { status, out } = runImageGate(lic);
    assert.equal(status, 1, `${lic}: ${out}`);
    assert.match(out, new RegExp(`FORBIDDEN \\(Cat X\\) bundled "voice-model": ${lic}`), `${lic}: ${out}`);
  }
});

test("image-licenses: CC-BY is permissive and CC-BY-SA needs a logged reason", () => {
  const a = runImageGate("CC-BY-4.0");
  assert.equal(a.status, 0, a.out);
  assert.match(a.out, /✓ gate:image-licenses — 0 pinned image\(s\) \+ 1 bundled component\(s\) declared & audited$/m, a.out);
  const b = runImageGate("CC-BY-SA-4.0");
  assert.equal(b.status, 1, b.out);
  assert.match(b.out, /bundled "voice-model" is Cat-B \(CC-BY-SA-4\.0\) with no `reason`/, b.out);
});

test("a gate run outside a checkout warns that it read no checkout, and still runs", () => {
  const { status, out } = runImageGate("MIT");
  assert.equal(status, 0, out);
  assert.match(out, /⚠ gates: \S+ holds no shared\/checks\/gates\.mjs — it is not the root of a checkout/, out);
});

test("a gate run from the root of the checkout does not warn", () => {
  const root = join(dirname(GATES), "..", "..");
  const r = spawnSync(process.execPath, [GATES, "lite-makefile"], { cwd: root, encoding: "utf8" });
  assert.equal(r.status, 0, `${r.stdout}\n${r.stderr}`);
  assert.doesNotMatch(r.stderr, /⚠ gates:/, r.stderr);
});
