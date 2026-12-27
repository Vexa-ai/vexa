// release-checks-gate: which run on a commit counts, and what blocks a release.
// Run: node --test shared/checks/release/tests/release-checks-gate.test.mjs
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { FULL_RUN, REQUIRED, exitCode, fullRunVerdict, verdict } from "../release-checks-gate.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const HERE = dirname(fileURLToPath(import.meta.url));
const sha = "a".repeat(40);
const status = (id, state, over = {}) => ({ id, context: "full-run", state, description: "6 of 6 parts green", creator: "somebody", ...over });
const run = (n, over = {}) => ({ head_sha: sha, head_branch: "v0.15.0", event: "push", status: "completed", conclusion: "success", run_number: n, html_url: `run/${n}`, ...over });

test("the newest run counts, a cancelled one and a pull request's do not", () => {
  const at = { sha };
  assert.equal(verdict([run(1, { conclusion: "failure" }), run(2)], at).state, "green");
  assert.equal(verdict([run(1), run(2, { conclusion: "failure" })], at).state, "failed");
  assert.equal(verdict([run(1), run(2, { conclusion: "cancelled" })], at).state, "green");
  assert.equal(verdict([run(1, { event: "pull_request" })], at).state, "missing");
  assert.equal(verdict([run(1), run(2, { status: "in_progress", conclusion: null })], at).state, "waiting");
  assert.equal(verdict([run(1, { head_sha: "b".repeat(40) })], at).state, "missing");
  for (const conclusion of ["skipped", "neutral", "timed_out", "startup_failure"]) assert.equal(verdict([run(1, { conclusion })], at).state, "failed");
});

test("with a tag, a branch's run on the same commit does not stand in for the tag's", () => {
  assert.equal(verdict([run(1, { head_branch: "main" })], { sha, tag: "v0.15.0" }).state, "missing");
  assert.equal(verdict([run(1), run(2, { head_branch: "main", conclusion: "failure" })], { sha, tag: "v0.15.0" }).state, "green");
});

test("the full run is the newest commit status of that name, and only a success is green", () => {
  assert.equal(fullRunVerdict([]).state, "missing");
  assert.equal(fullRunVerdict([status(1, "success", { context: "DCO" })]).state, "missing");
  assert.deepEqual(fullRunVerdict([status(1, "success")]), { state: "green", why: "6 of 6 parts green, set by somebody" });
  assert.equal(fullRunVerdict([status(1, "success"), status(2, "failure")]).state, "failed");
  assert.equal(fullRunVerdict([status(2, "success"), status(1, "failure")]).state, "green");
  assert.equal(fullRunVerdict([status(1, "success"), status(2, "pending")]).state, "waiting");
  assert.equal(fullRunVerdict([status(1, "error")]).state, "failed");
});

test("a release asks for the full run, the scans and the sign-offs", () => {
  assert.deepEqual(REQUIRED, [FULL_RUN, "security.yml", "sign-off.yml"]);
});

test("only all green passes; a failure is told apart from no verdict", () => {
  assert.equal(exitCode(["green", "green", "green"]), 0);
  assert.equal(exitCode(["green", "failed", "waiting"]), 1);
  assert.equal(exitCode(["green", "missing", "green"]), 3);
  assert.equal(exitCode(["green", "unreadable", "green"]), 3);
});

test("every required workflow exists and runs on a version tag", async () => {
  const { readFileSync } = await import("node:fs");
  for (const f of REQUIRED.filter((name) => name !== FULL_RUN)) {
    const path = join(HERE, "..", "..", "..", "..", ".github", "workflows", f);
    assert.ok(existsSync(path), f);
    assert.match(readFileSync(path, "utf8"), /^ {4}tags: \["v\*"\]$/m, f);
  }
});

test("the command reads the runs through gh and exits by the verdict", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "checks-gate-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const gh = (body) => { writeFileSync(join(dir, "gh"), `#!/bin/sh\n${body}\n`); chmodSync(join(dir, "gh"), 0o755); };
  const go = (...args) => spawnSync(process.execPath, [join(HERE, "..", "release-checks-gate.mjs"), ...args], {
    encoding: "utf8", env: { ...process.env, PATH: `${dir}${delimiter}${process.env.PATH}`, GITHUB_REPOSITORY: "o/r" } });
  const answers = (full, others = `echo '${JSON.stringify([run(1)])}'`) => gh(`case "$2" in */commits/${sha}/statuses*) echo '${JSON.stringify(full)}';; *) ${others};; esac`);
  answers([status(1, "success")]);
  assert.equal(go("--sha", sha, "--tag", "v0.15.0").status, 0);
  for (const [full, code, said] of [[[], 3, "missing"], [[status(1, "pending")], 3, "waiting"], [[status(1, "failure")], 1, "failed"]]) {
    answers(full);
    const held = go("--sha", sha);
    assert.equal(held.status, code, said);
    assert.match(held.stdout, new RegExp(`❌ full-run: ${said}`));
  }
  answers([status(1, "success")], `case "$2" in *security.yml*) echo '${JSON.stringify([run(1, { conclusion: "failure" })])}';; *) echo '${JSON.stringify([run(1)])}';; esac`);
  const red = go("--sha", sha);
  assert.equal(red.status, 1);
  assert.match(red.stdout, /❌ security\.yml: failed run\/1/);
  const only = go("--sha", sha, "--only", "fast.yml,sign-off.yml");
  assert.equal(only.status, 0);
  assert.match(only.stdout, /✅ fast\.yml: green[\s\S]*✅ sign-off\.yml: green/);
  assert.doesNotMatch(only.stdout, /full-run|security\.yml/);
  assert.equal(go("--sha", sha, "--only", "").status, 2);
  gh("echo 'HTTP 502' >&2; exit 1");
  assert.equal(go("--sha", sha).status, 3);
  assert.equal(go("--sha", "main").status, 2);
});
