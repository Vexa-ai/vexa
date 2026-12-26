import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { SERVICE_MODULES, SURFACES, VERSION_FILE, checkVersions, setVersion, sourceVersion } from "../version.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

test("every version surface of this tree reads what VERSION reads", () => {
  assert.deepEqual(checkVersions(), []);
});

function copyTree() {
  const real = join(dirname(new URL(import.meta.url).pathname), "..", "..", "..", "..");
  const dir = mkdtempSync(join(tmpdir(), "vexa-version-"));
  for (const f of [VERSION_FILE, ...new Set(SURFACES.map((s) => s.file))]) {
    mkdirSync(dirname(join(dir, f)), { recursive: true });
    writeFileSync(join(dir, f), readFileSync(join(real, f)));
  }
  return dir;
}

test("a surface left behind is named, with what it says and what VERSION says", () => {
  const dir = copyTree();
  const p = join(dir, "meetings/shared/deploy/helm/charts/vexa/Chart.yaml");
  writeFileSync(p, readFileSync(p, "utf8").replace(/^appVersion:.*$/m, 'appVersion: "9.9.9"'));
  const bad = checkVersions(dir);
  assert.equal(bad.length, 1);
  assert.equal(bad[0].file, "meetings/shared/deploy/helm/charts/vexa/Chart.yaml");
  assert.equal(bad[0].found, "9.9.9");
  assert.equal(bad[0].want, sourceVersion(dir));
});

test("set writes one version to VERSION and every surface, and nothing else changes", () => {
  const dir = copyTree();
  const before = readFileSync(join(dir, "shared/docs/docs/changelog.mdx"), "utf8");
  setVersion("1.2.3", dir);
  assert.equal(sourceVersion(dir), "1.2.3");
  assert.deepEqual(checkVersions(dir), []);
  const after = readFileSync(join(dir, "shared/docs/docs/changelog.mdx"), "utf8");
  assert.equal(after.split("\n").length, before.split("\n").length);
  assert.equal(readFileSync(join(dir, VERSION_FILE), "utf8"), "1.2.3\n");
  assert.equal(JSON.parse(readFileSync(join(dir, "package.json"), "utf8")).version, "1.2.3");
  assert.equal(new Set(SERVICE_MODULES.map((f) => readFileSync(join(dir, f), "utf8"))).size, 1);
});

test("set writes only the project's own entry of a uv.lock", () => {
  const dir = copyTree();
  const p = join(dir, "meetings/runtime/uv.lock");
  const before = readFileSync(p, "utf8").split("\n");
  setVersion("1.2.3", dir);
  const after = readFileSync(p, "utf8").split("\n");
  const changed = after.flatMap((line, i) => (line === before[i] ? [] : [i]));
  assert.equal(changed.length, 1);
  assert.equal(after[changed[0]], 'version = "1.2.3"');
  assert.equal(after[changed[0] - 1], 'name = "vexa-runtime"');
});

test("a VERSION file that does not hold a version is refused", () => {
  const dir = copyTree();
  writeFileSync(join(dir, VERSION_FILE), "v012\n");
  assert.throws(() => checkVersions(dir), /does not hold a version/);
});

test("set refuses something that is not a version", () => {
  assert.throws(() => setVersion("v1.2", copyTree()), /not a version/);
});
