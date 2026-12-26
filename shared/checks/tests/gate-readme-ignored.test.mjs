// gate:readme (and every gate that walks directories) counts the tree, not the build output.
//
// A client build may write gitignored directories, each with a generated README. The directory walk read the filesystem, so after any build gate:readme counted
// two more directories and arch-report's committed map went stale (567 → 569). This drives the real
// gates.mjs in a throwaway git repository: an ignored directory is not counted, a tracked one is.
//
// Run: node --test shared/checks/tests/gate-readme-ignored.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "./test-tree.mjs";

guardTree();

const GATES = join(dirname(fileURLToPath(import.meta.url)), "..", "gates.mjs");
const readme = (cwd) => execFileSync("node", [GATES, "readme"], { cwd, stdio: ["ignore", "pipe", "pipe"] }).toString();
const write = (root, rel, text) => { mkdirSync(dirname(join(root, rel)), { recursive: true }); writeFileSync(join(root, rel), text); };

test("a gitignored directory is build output: gate:readme does not count it", () => {
  const root = mkdtempSync(join(tmpdir(), "gate-readme-"));
  try {
    execFileSync("git", ["init", "-q"], { cwd: root });
    write(root, "README.md", "root\n");
    write(root, "app/README.md", "app\n");
    write(root, "app/.gitignore", "/public/generated\n");
    write(root, "app/public/README.md", "public\n");
    assert.match(readme(root), /gate:readme — 3 dirs/);
    write(root, "app/public/generated/README.md", "generated\n");
    write(root, "app/public/generated/wasm/README.md", "generated\n");
    assert.match(readme(root), /gate:readme — 3 dirs/, "the ignored tree is not the repository's");
    write(root, "app/public/tracked/README.md", "tracked\n");
    assert.match(readme(root), /gate:readme — 4 dirs/, "a directory git does not ignore still counts");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a folder named tests, and all under it, needs no README; any other folder does", () => {
  const root = mkdtempSync(join(tmpdir(), "gate-readme-"));
  try {
    execFileSync("git", ["init", "-q"], { cwd: root });
    write(root, "README.md", "root\n");
    write(root, "app/README.md", "app\n");
    write(root, "app/tests/fixtures/one.json", "{}\n");
    assert.match(readme(root), /gate:readme — 2 dirs/);
    write(root, "app/testsuite/one.json", "{}\n");
    assert.throws(() => readme(root), (e) => /missing\/empty README: app\/testsuite\//.test(e.stdout + e.stderr));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a folder inside a module needs no README where the module's README names it", () => {
  const root = mkdtempSync(join(tmpdir(), "gate-readme-"));
  const missing = (dir) => assert.throws(() => readme(root), (e) => (e.stdout + e.stderr).includes(`missing/empty README: ${dir}/ `));
  try {
    execFileSync("git", ["init", "-q"], { cwd: root });
    write(root, "README.md", "root: app/ and plain/\n");
    write(root, "app/package.json", "{}\n");
    write(root, "app/README.md", "`src/chat/reader.ts` reads the chat\n");
    write(root, "app/src/chat/reader.ts", "\n");
    assert.match(readme(root), /gate:readme — 4 dirs/);
    write(root, "app/src/video/one.ts", "\n");
    missing("app/src/video");
    write(root, "app/README.md", "src/\n  chat/   reads the chat\n  video/  the picture\n");
    assert.match(readme(root), /gate:readme — 5 dirs/);
    write(root, "app/src/video/package.json", "{}\n");
    missing("app/src/video"); // a module of its own needs its own page
    write(root, "app/src/video/README.md", "the picture\n");
    write(root, "plain/one.txt", "\n");
    missing("plain"); // a top folder too, whatever the root's page says
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
