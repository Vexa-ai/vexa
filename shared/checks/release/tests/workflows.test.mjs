// Workflow properties that are not a gate's: which images a step runs.
// Run: node --test shared/checks/release/tests/workflows.test.mjs
import test from "node:test";
import { guardTree } from "../../tests/test-tree.mjs";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const WF = join(ROOT, ".github", "workflows");
const read = (f) => readFileSync(join(WF, f), "utf8");

guardTree();

// R6-30: an image a step runs (an action's `image:` input) is pinned by digest. setup-qemu-action runs
// binfmt privileged in a job that holds the registry token.
test("every image a workflow step names in `with: image:` is pinned by digest", () => {
  const unpinned = [];
  for (const f of readdirSync(WF).filter((n) => /\.ya?ml$/.test(n))) {
    for (const m of read(f).matchAll(/^\s+image:\s*["']?([^\s"'#]+)/gm)) {
      const ref = m[1];
      if (ref.includes("${{") || ref.startsWith("[")) continue;   // a matrix value or its list, scanned not run
      if (!/@sha256:[0-9a-f]{64}$/.test(ref)) unpinned.push(`${f}: ${ref}`);
    }
  }
  assert.deepEqual(unpinned, []);
});

// The Docker Hub login may push the images people run. It is a secret of GitHub environments that admit
// `main` and version tags only, so a job that reads it names one of them.
const LOGIN = /secrets\.DOCKERHUB_/;
const LOGIN_ENVIRONMENTS = ["release", "release-promote"];
function jobsOf(yaml) {
  const jobs = {};
  let name;
  for (const line of yaml.slice(yaml.search(/^jobs:/m)).split("\n").slice(1)) {
    const key = /^ {2}([\w-]+):/.exec(line);
    if (key) jobs[name = key[1]] = "";
    else if (name && !/^\s*#/.test(line)) jobs[name] += `${line}\n`;
  }
  return jobs;
}
// A job that calls a workflow cannot name an environment: it passes the secret by name, and the called jobs name theirs.
const callsAWorkflow = (job) => /^ {4}uses:/m.test(job);
const environmentOf = (job) => /^ {4}environment:\s*(?:\{\s*name:\s*)?([\w-]+)/m.exec(job)?.[1];

test("every job that reads the Docker Hub login names a protected environment", () => {
  const open = [];
  let readers = 0;
  for (const f of readdirSync(WF).filter((n) => /\.ya?ml$/.test(n))) {
    for (const [name, job] of Object.entries(jobsOf(read(f)))) {
      if (!LOGIN.test(job) || callsAWorkflow(job)) continue;
      readers += 1;
      if (!LOGIN_ENVIRONMENTS.includes(environmentOf(job))) open.push(`${f}: ${name}`);
    }
  }
  assert.ok(readers >= 15, `only ${readers} jobs were read`);
  assert.deepEqual(open, []);
});

// `secrets: inherit` would hand a called workflow every secret of the repository.
test("a called workflow is given its secrets by name", () => {
  for (const f of readdirSync(WF).filter((n) => /\.ya?ml$/.test(n))) assert.doesNotMatch(read(f), /secrets:\s*inherit/, f);
});

// A cache is written by one run and read by another, so a run on a lesser branch could hand a release its tools.
test("the checks a release waits for keep no scanner or uv cache between runs", () => {
  const kept = [];
  for (const f of ["gates.yml", "security.yml", "fast.yml", "release-candidate.yml", "release-images.yml"]) {
    const steps = read(f).split(/^ {6}- /m).slice(1);
    for (const s of steps) {
      if (/astral-sh\/setup-uv@/.test(s) && !/enable-cache:\s*false/.test(s)) kept.push(`${f}: setup-uv`);
      if (/aquasecurity\/trivy-action@/.test(s) && !/\bcache:\s*["']?false/.test(s)) kept.push(`${f}: trivy-action`);
    }
  }
  assert.deepEqual(kept, []);
});
