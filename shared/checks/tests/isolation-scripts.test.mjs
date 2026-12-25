/**
 * isolation-scripts.test.mjs — each package's scripts/check-isolation.js names an undeclared package that its src/
 * loads by a side-effect import (`import 'x'`) or a dynamic one (`import('x')`), and passes a src/ that loads only
 * its own files.
 *
 * Each script runs in a copy of its package, never in the checkout: the package's top-level files, its other
 * top-level folders left empty, and a planted src/. The join module's script is not held to this yet: its
 * tests load a file outside the package that way.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { copyFileSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { guardTree, REPO } from "./test-tree.mjs";

guardTree();

const NOT_YET = new Set(["meetings/bot/modules/join/scripts/check-isolation.js"]);
const SCRIPTS = execFileSync("git", ["-C", REPO, "ls-files", "*scripts/check-isolation.js"], { encoding: "utf8" })
  .split("\n").filter(Boolean).filter((s) => !NOT_YET.has(s));

function runWith(t, script, source) {
  const root = mkdtempSync(join(tmpdir(), "isolation-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const pkg = dirname(dirname(script));
  for (const e of readdirSync(join(REPO, pkg), { withFileTypes: true })) {
    if (e.isFile()) copyFileSync(join(REPO, pkg, e.name), join(root, e.name));
    else if (e.isDirectory() && e.name !== "node_modules") mkdirSync(join(root, e.name));
  }
  copyFileSync(join(REPO, script), join(root, "scripts", "check-isolation.js"));
  for (const ext of ["ts", "js"]) writeFileSync(join(root, "src", `planted.${ext}`), source);
  const r = spawnSync("node", [join(root, "scripts", "check-isolation.js")], { encoding: "utf8" });
  return { code: r.status, out: `${r.stdout}${r.stderr}` };
}

test("there are isolation scripts to hold", () => assert.ok(SCRIPTS.length >= 20, SCRIPTS.join("\n")));

for (const script of SCRIPTS) {
  test(`${script} passes a src/ that loads only its own files`, (t) => {
    const r = runWith(t, script, "import { a } from './planted';\nexport const b = () => import('./planted');\n");
    assert.equal(r.code, 0, r.out);
  });
  test(`${script} names a side-effect import of an undeclared package`, (t) => {
    const r = runWith(t, script, "import 'undeclared-side-effect';\n");
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /undeclared-side-effect/);
  });
  test(`${script} names a dynamic import of an undeclared package`, (t) => {
    const r = runWith(t, script, "export const load = () => import('undeclared-dynamic');\n");
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /undeclared-dynamic/);
  });
}
