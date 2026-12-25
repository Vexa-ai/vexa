// Tests OF library_copies.py: each pair it names is compared, and a pair it cannot find is an error,
// so a renamed file or folder cannot end the comparison in silence. Runs on copies of this tree's pairs.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cpSync, mkdtempSync, renameSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const PAIRS = [
  "meetings/shared/contracts/config.v1/preflight.py", "meetings/shared/library/vexa_shared/settings_check",
  "meetings/shared/contracts/outbound-url.v1/ssrf.py", "meetings/shared/library/vexa_shared/outbound_url",
];

function copyPairs() {
  const root = mkdtempSync(join(tmpdir(), "library-copies-"));
  for (const p of PAIRS) cpSync(join(REPO, p), join(root, p), { recursive: true });
  return root;
}
const run = (root) => spawnSync("python3", [join(REPO, "shared/checks/tree/library_copies.py"), root], { encoding: "utf8" });

test("this tree's pairs agree", () => {
  const root = copyPairs();
  try {
    const r = run(root);
    assert.equal(r.status, 0, r.stdout + r.stderr);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("a renamed library folder exits 1 and is named", () => {
  const root = copyPairs();
  try {
    renameSync(join(root, "meetings/shared/library/vexa_shared/outbound_url"), join(root, "meetings/shared/library/vexa_shared/outbound"));
    const r = run(root);
    assert.equal(r.status, 1);
    assert.match(r.stdout, /meetings\/shared\/library\/vexa_shared\/outbound_url not found/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});

test("a renamed contract file exits 1 and is named", () => {
  const root = copyPairs();
  try {
    renameSync(join(root, "meetings/shared/contracts/config.v1/preflight.py"), join(root, "meetings/shared/contracts/config.v1/check.py"));
    const r = run(root);
    assert.equal(r.status, 1);
    assert.match(r.stdout, /meetings\/shared\/contracts\/config\.v1\/preflight\.py not found/);
  } finally { rmSync(root, { recursive: true, force: true }); }
});
