import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { aptOverHttp, aptRedirects, check, lockOf, looseInstalls, npmLock, pnpmLock, uvLock } from "../tree/lock-files.mjs";
import { guardTree } from "./test-tree.mjs";

guardTree();

test("every lock file of the tree names its packages by hash, and every install takes it", () => {
  const { locks, wrong } = check(join(dirname(fileURLToPath(import.meta.url)), "..", "..", ".."));
  assert.deepEqual(wrong, []);
  assert.ok(locks >= 20, `only ${locks} lock files were read`);
});

test("an npm entry from the registry without a sha512 is named; a link, a bundled one and the root are not", () => {
  const lock = (p) => JSON.stringify({ packages: { "": { name: "x" }, ...p } });
  assert.equal(npmLock(lock({ "node_modules/a": { version: "1.0.0" } })).length, 1);
  assert.equal(npmLock(lock({ "node_modules/a": { version: "1.0.0", integrity: "sha1-abc=" } })).length, 1);
  assert.deepEqual(npmLock(lock({ "node_modules/a": { version: "1.0.0", integrity: "sha512-abc==" }, "node_modules/l": { link: true },
    "node_modules/a/node_modules/b": { version: "2.0.0", inBundle: true } })), []);
});

test("the same for pnpm and uv", () => {
  assert.equal(pnpmLock("  a@1.0.0:\n    resolution: {tarball: https://example.com/a.tgz}\n").length, 1);
  assert.deepEqual(pnpmLock("  a@1.0.0:\n    resolution: {integrity: sha512-abc==}\n"), []);
  assert.equal(uvLock('    { url = "https://example.com/a.whl", size = 1 },\n').length, 1);
  assert.deepEqual(uvLock(`    { url = "https://example.com/a.whl", hash = "sha256:${"a".repeat(64)}", size = 1 },\n`), []);
});

test("an install that chooses its own versions is named", () => {
  for (const line of ["RUN npm install --no-audit", "RUN npm i", "RUN pnpm install", "RUN pnpm install --frozen-lockfile=false"])
    assert.equal(looseInstalls(line).length, 1, line);
  for (const line of ["RUN npm ci", "RUN pnpm install --frozen-lockfile", "RUN pnpm install --frozen-lockfile --ignore-scripts", "# npm install"])
    assert.deepEqual(looseInstalls(line), [], line);
});

test("a lock kept apart from its package.json is held to it", () => {
  const lock = JSON.stringify({ packages: { "": { dependencies: { a: "^1" } } } });
  assert.deepEqual(lockOf(JSON.stringify({ dependencies: { a: "^1" } }), lock), []);
  assert.equal(lockOf(JSON.stringify({ dependencies: { a: "^2" } }), lock).length, 1);
});

test("an apt call that would follow a redirect is named", () => {
  const no = "-o Acquire::http::AllowRedirect=false";
  assert.deepEqual(aptRedirects(`RUN apt-get update ${no} && apt-get install ${no} -y curl && apt-get clean && rm -rf /var/lib/apt/lists/*\n# apt-get update`), []);
  for (const line of ["RUN apt-get update", `RUN apt-get update ${no} && apt-get install -y curl`, "RUN apt install curl"])
    assert.equal(aptRedirects(line).length, 1, line);
});

test("a base with an old GnuPG that takes its package lists over http is named", () => {
  const base = "FROM mcr.microsoft.com/playwright:v1.56.0-noble@sha256:0 AS a\n";
  const sed = "sed -i 's|http://|https://|' /etc/apt/sources.list.d/ubuntu.sources";
  assert.deepEqual(aptOverHttp(`${base}RUN ${sed} \\\n && apt-get update\n`), []);
  assert.deepEqual(aptOverHttp(`${base}COPY a b\nFROM python:3.12-slim\nRUN apt-get update\n`), []);
  assert.equal(aptOverHttp(`${base}RUN ${sed}\n${base}RUN apt-get update && ${sed}\n`).length, 1);
});

test("a tracked recipe or lock that is missing from the tree is named, not passed over", (t) => {
  const root = mkdtempSync(join(tmpdir(), "lock-files-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const git = (...args) => execFileSync("git", ["-C", root, "-c", "core.hooksPath=/dev/null", ...args]);
  git("init", "-q");
  writeFileSync(join(root, "Dockerfile.env"), "FROM scratch\n");
  git("add", "Dockerfile.env");
  rmSync(join(root, "Dockerfile.env"));
  assert.deepEqual(check(root).wrong, ["Dockerfile.env: tracked, but not in the tree, so nothing here could read it"]);
});
