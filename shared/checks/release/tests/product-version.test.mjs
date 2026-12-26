// Tests OF the product-version checker, the instrument gate:product-version trusts.
//
// Each case plants one file in a mkdtemp tree that holds VERSION and its surfaces, so it asserts the
// RULE rather than today's tree. The last case runs against THIS repository: the tip is green.
import { test } from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { ALLOW_PATH, checkProductVersion } from "../product-version.mjs";
import { SURFACES, VERSION_FILE, setVersion } from "../version.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
// These surfaces also name old versions, which the real allow list covers; the fixture states only the current one.
const STAMP = "docs-reflects: 0.0.1\nThese docs reflect Vexa `v0.0.1`\n";

function check(files, allow = {}) {
  const root = mkdtempSync(join(tmpdir(), "product-version-"));
  const put = (p, body) => { mkdirSync(join(root, dirname(p)), { recursive: true }); writeFileSync(join(root, p), body); };
  try {
    for (const f of [VERSION_FILE, ...SURFACES.map((s) => s.file)]) {
      mkdirSync(join(root, dirname(f)), { recursive: true });
      copyFileSync(join(REPO, f), join(root, f));
    }
    put("shared/docs/docs/changelog.mdx", STAMP);
    setVersion("1.2.3", root);
    for (const [p, body] of Object.entries(files)) put(p, typeof body === "function" ? body(readFileSync(join(root, p), "utf8")) : body);
    put(ALLOW_PATH, JSON.stringify({ allow }));
    return checkProductVersion(root).errs;
  } finally { rmSync(root, { recursive: true, force: true }); }
}

test("a tree whose surfaces all read VERSION, and nothing else states one, is clean", () => {
  assert.deepEqual(check({}), []);
});

test("a surface that differs from VERSION goes red, naming both numbers", () => {
  const errs = check({ "meetings/runtime/pyproject.toml": (t) => t.replace('version = "1.2.3"', 'version = "1.2.2"') });
  assert.equal(errs.length, 1);
  assert.match(errs[0], /meetings\/runtime\/pyproject\.toml reads 1\.2\.2, VERSION reads 1\.2\.3/);
});

for (const [what, file, body, version] of [
  ["a new Python project", "core/new/pyproject.toml", '[project]\nname = "vexa-new"\nversion = "1.2.3"\n', "1.2.3"],
  ["a new package manifest", "clients/new/package.json", '{\n  "name": "new",\n  "version": "1.2.3"\n}\n', "1.2.3"],
  ["a second chart", "meetings/shared/deploy/helm/charts/new/Chart.yaml", "name: new\nversion: 1.2.3\n", "1.2.3"],
  ["a version argument", "core/new/src/new/app.py", 'app = FastAPI(title="new", version="1.2.3")\n', "1.2.3"],
  ["a number in a service title", "core/new/src/new/app.py", 'app = FastAPI(title="Vexa New API (v1.2)")\n', "v1.2"],
  ["a number in a heading", "deploy/new/README.md", "# New thing (v1.2)\n", "v1.2"],
  ["an image tag", "deploy/new/run.sh", "docker run vexaai/vexa-lite:v1.2.3\n", "v1.2.3"],
  ["an image tag default", "deploy/new/compose.yml", "image: vexaai/vexa-lite:x\nenv: IMAGE_TAG=v1.2.3\n", "v1.2.3"],
]) {
  test(`${what} that states the version outside the surfaces goes red, even with the right number`, () => {
    const errs = check({ [file]: body });
    assert.equal(errs.length, 1, errs.join("\n"));
    assert.ok(errs[0].startsWith(`${file}:`), errs[0]);
    assert.ok(errs[0].includes(`writes the version ${version} `), errs[0]);
  });
}

test("a second version on a surface file, off the line the release tool writes, goes red", () => {
  const errs = check({ "server.json": (t) => t.replace(/^\{$/m, '{\n  "image": "vexaai/vexa-mcp:v0.15.0",') });
  assert.equal(errs.length, 1, errs.join("\n"));
  assert.match(errs[0], /^server\.json:2 writes the version v0\.15\.0/);
});

test("prose about an old release, a contract name, a lock file and a test are not declarations", () => {
  assert.deepEqual(check({
    "shared/docs/docs/page.mdx": "A bot older than v0.13.2 sends no signature. See api.v1. Checked 2026-07-19 (v0.12.15)\n",
    "core/new/contracts/api.v1/golden/A.json": '{\n  "version": "0.12.0"\n}\n',
    "core/new/uv.lock": 'name = "vexa-new"\nversion = "0.1.0"\n',
    "core/new/tests/test_app.py": 'IMAGE = "vexaai/vexa-bot:v0.12.0"\n',
    "deploy/new/compose.yml": "image: valkey/valkey:8.1.9\n",
  }), []);
});

test("an allowed place passes, by file and by folder; an entry that excuses nothing or gives no reason goes red", () => {
  const lib = { "packages/lib/package.json": '{\n  "version": "0.4.1"\n}\n' };
  assert.deepEqual(check(lib, { "packages/lib/package.json": "its own version" }), []);
  assert.deepEqual(check(lib, { "packages/": "their own versions" }), []);
  assert.match(check({}, { "packages/": "their own versions" }).join(), /packages\/ excuses nothing any more/);
  assert.match(check(lib, { "packages/": "" }).join(), /packages\/ gives no reason/);
});

test("this repository is clean", () => {
  assert.deepEqual(checkProductVersion(REPO).errs, []);
});
