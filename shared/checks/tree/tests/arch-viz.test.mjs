// Tests OF arch-viz's command line: a selector it cannot draw is an error, and the run says so in
// its exit code. Each run reads this repository's model and writes nothing, since no view is drawn.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const viz = (...args) => spawnSync(process.execPath, ["shared/checks/tree/arch-viz.mjs", ...args], { cwd: REPO, encoding: "utf8" });

test("a selector arch-viz does not know exits 1", () => {
  const r = viz("type:service");
  assert.equal(r.status, 1);
  assert.match(r.stderr, /unknown selector 'type:service'/);
});

test("a cluster, flow or carrier the model does not hold exits 1", () => {
  for (const [selector, said] of [["cluster:no-such", /no cluster/], ["flow:no-such", /no flow/], ["path:no-such", /not a data carrier/]]) {
    const r = viz(selector);
    assert.equal(r.status, 1, selector);
    assert.match(r.stderr, said, selector);
  }
});

test("the selector list exits 0", () => {
  const r = viz();
  assert.equal(r.status, 0);
  assert.match(r.stdout, /flow:live-transcript-flow/);
});
