// A service may keep its package in src/ or beside its README; a check finds the same file in both.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { candidates, importsShared, packagesOf, sourceOf, whereIs } from "../service-layouts.mjs";
import { checkFact } from "../parity.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

function tree(t, files) {
  const root = mkdtempSync(join(tmpdir(), "vexa-layout-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}
const OLD = "meetings/runtime/src/runtime_kernel/";
const NEW = "meetings/runtime/vexa_runtime/";

test("a file is found in either layout, under its new name too", (t) => {
  const before = tree(t, { [`${OLD}config.v1.json`]: "{}" });
  assert.equal(whereIs(`${OLD}config.v1.json`, before), `${OLD}config.v1.json`);
  assert.deepEqual(sourceOf("meetings/runtime", before), ["meetings/runtime/src"]);
  const after = tree(t, { [`${NEW}service/config.v1.json`]: "{}", [`${NEW}version.py`]: "", "meetings/runtime/doubles/x.py": "" });
  assert.equal(whereIs(`${OLD}config.v1.json`, after), `${NEW}service/config.v1.json`);
  assert.equal(whereIs(`${OLD}release_version.py`, after), `${NEW}version.py`);
  assert.deepEqual(packagesOf("meetings/runtime", after), ["meetings/runtime/vexa_runtime"]);
  assert.equal(whereIs(`${OLD}gone.py`, after), `${OLD}gone.py`);
});

test("of two files with one name, the one in the folder of the same name is meant", (t) => {
  const root = tree(t, { [`${NEW}bundle/codec.py`]: "", [`${NEW}recordings/codec.py`]: "" });
  assert.deepEqual(candidates(`${OLD}bundle/codec.py`, root), [`${NEW}bundle/codec.py`]);
  assert.equal(candidates(`${OLD}codec.py`, root).length, 2);
});

const fact = {
  id: "guard", fact: "the guard", kind: "file-bytes", enforced: true, library: "vexa_shared.outbound_url",
  sites: [{ path: "meetings/shared/contracts/g.v1/ssrf.py" }, { path: `${OLD}ssrf.py` }],
};
const base = { "meetings/shared/contracts/g.v1/ssrf.py": "A = 1\n", "meetings/shared/library/vexa_shared/outbound_url/__init__.py": "" };

test("a copy that moved is still compared", (t) => {
  assert.equal(checkFact(fact, tree(t, { ...base, [`${NEW}http/ssrf.py`]: "A = 1\n" })).errs.length, 0);
  assert.equal(checkFact(fact, tree(t, { ...base, [`${NEW}http/ssrf.py`]: "A = 2\n" })).errs.length, 1);
});

test("a copy may be gone only when the service imports the library", (t) => {
  const uses = tree(t, { ...base, [`${NEW}http.py`]: "from vexa_shared.outbound_url import check\n" });
  assert.equal(importsShared(`${OLD}ssrf.py`, "vexa_shared.outbound_url", uses), true);
  assert.equal(checkFact(fact, uses).errs.length, 0);
  assert.equal(checkFact(fact, tree(t, { ...base, [`${NEW}http.py`]: "import os\n" })).errs.length, 1);
  assert.equal(checkFact(fact, tree(t, { ...base, [`${NEW}tests/test_http.py`]: "from vexa_shared.outbound_url import check\n" })).errs.length, 1);
});
