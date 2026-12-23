// `check` runs the list in `parts`, and a run of some of it is never reported as the whole.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { guardTree, REPO } from "./test-tree.mjs";

guardTree();

const env = { ...process.env }; delete env.GITHUB_EVENT_NAME; delete env.NODE_TEST_CONTEXT;
const check = (...args) => spawnSync(join(REPO, "shared/checks/check"), args, { cwd: "/", encoding: "utf8", env });

test("every script that parts names is there", () => {
  const scripts = readFileSync(join(REPO, "shared/checks/parts"), "utf8").match(/shared\/checks\/[\w/-]+\.mjs/g);
  assert.ok(scripts.length >= 5);
  for (const s of scripts) assert.ok(existsSync(join(REPO, s)), s);
});

test("one part by the start of its name, from any folder", () => {
  const r = check("fast", "secret", "--since", "HEAD");
  assert.equal(r.status, 0, r.stdout + r.stderr);
  assert.match(r.stdout, /ran only secrets: green .* not the whole check/);
});

test("a call that names nothing to run is refused", () => {
  assert.equal(check("fast", "no-such-part").status, 2);
  assert.equal(check("--since").status, 2);
  assert.equal(check("--sinse", "HEAD").status, 2);
});
