// Tests of the check behind gate:image-sources. All but the last run against a small tree made here.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { checkImageSources, copySources, describe } from "../image-sources.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

function missing(files) {
  const root = mkdtempSync(join(tmpdir(), "image-sources-"));
  try {
    for (const [path, text] of Object.entries(files)) {
      mkdirSync(join(root, dirname(path)), { recursive: true });
      writeFileSync(join(root, path), text);
    }
    return checkImageSources(root).missing.map(describe);
  } finally { rmSync(root, { recursive: true, force: true }); }
}

const SERVICE = { "package.json": "{}", "app/src/main.py": "", "app/pyproject.toml": "" };

test("a removed folder is named with its line", () => {
  assert.deepEqual(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY package.json ./\nCOPY core ./core\nCOPY app ./app\n" }),
    ["app/Dockerfile:3 copies core, which is not in the repository"]);
});

test("the context may be the Dockerfile's own folder or one above it", () => {
  assert.deepEqual(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY pyproject.toml ./\nCOPY src/ ./src\n" }), []);
  assert.deepEqual(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY --chown=a:b app/src package.json ./\n" }), []);
});

test("one source missing among several on a continued line", () => {
  assert.deepEqual(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY src \\\n  # the lock\n  uv.lock \\\n  ./\n" }),
    ["app/Dockerfile:2 copies uv.lock, which is not in app"]);
});

test("a pattern may match nothing beside another source, not alone", () => {
  assert.deepEqual(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY pyproject.toml uv.lock* ./\n" }), []);
  assert.equal(missing({ ...SERVICE, "app/Dockerfile": "FROM x\nCOPY src/ ./\nCOPY uv.lock* ./\n" }).length, 1);
});

test("a dist folder is asked of the package that writes it", () => {
  assert.deepEqual(missing({ ...SERVICE, "Dockerfile": "FROM x\nCOPY app/dist/ ./dist\n" }), []);
  assert.equal(missing({ ...SERVICE, "Dockerfile": "FROM x\nCOPY gone/dist/ ./dist\n" }).length, 1);
});

test("another stage, a URL, a here-document and a build argument are not sources in the context", () => {
  assert.deepEqual(copySources('COPY --from=a /x /y\nADD https://example.test/a /a\nCOPY <<EOF /b\nEOF\nCOPY $DIR /c\nCOPY ["a b", "/d"]\n'),
    [{ line: 6, sources: ["a b"] }]);
});

test("this repository: every copied source exists", () => {
  const { missing: found, images } = checkImageSources();
  assert.deepEqual(found.map(describe), []);
  assert.ok(images > 10, `only ${images} Dockerfiles were read`);
});
