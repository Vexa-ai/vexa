// Workflow properties that are not a gate's: which images a step runs.
// Run: node --test shared/checks/release/tests/workflows.test.mjs
import test from "node:test";
import { guardTree } from "../../tests/test-tree.mjs";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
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

// The Docker Hub login may push the images people run. A job that reads it names one of the
// GitHub environments below, so the login can be kept there, under their rules for branches and tags.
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

// GitHub empties a job output that holds a secret's value. The account's name is the value of DOCKERHUB_USERNAME,
// so an output with "vexaai" in it arrives empty: the scan job then has no list to start from, and the run ends
// "failure" with no failed job.
const ACCOUNT = "vexaai";
/** Run lines of a workflow as its shell would, and read what they write to $GITHUB_OUTPUT. */
function outputsOf(script, env) {
  const dir = mkdtempSync(join(tmpdir(), "outputs-"));
  try {
    const file = join(dir, "out");
    writeFileSync(file, "");
    const r = spawnSync("bash", ["-euo", "pipefail", "-c", script], { encoding: "utf8", env: { ...process.env, ...env, GITHUB_OUTPUT: file } });
    assert.equal(r.status, 0, r.stderr);
    return Object.fromEntries(readFileSync(file, "utf8").trim().split("\n").map((l) => [l.slice(0, l.indexOf("=")), l.slice(l.indexOf("=") + 1)]));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}
const allImages = () => {
  const r = spawnSync("node", [join(ROOT, "shared/checks/release/image-names.mjs"), "images"], { encoding: "utf8" });
  assert.equal(r.status, 0, r.stderr);
  return r.stdout.trim().split(/\s+/);
};

test("the list of images to scan reaches the scan job, and names every image there", () => {
  const yaml = read("release-candidate.yml");
  const line = yaml.match(/^ +(\{ echo "version=\$VERSION".*>> "\$GITHUB_OUTPUT")$/m)?.[1];
  assert.ok(line, "the line that writes the outputs of resolve");
  const out = outputsOf(line, { VERSION: "v1.2.3-rc.1", PRE: "true", ALL_IMAGES: allImages().join(" ") });
  for (const [name, value] of Object.entries(out)) assert.ok(!value.includes(ACCOUNT), `output ${name} holds "${ACCOUNT}"`);
  const ref = yaml.match(/^ +image-ref: (\S*)\$\{\{ matrix\.image \}\}:/m)?.[1];
  assert.deepEqual(JSON.parse(out.images).map((name) => ref + name), allImages());
});

test("the base candidate's service images reach the bot's delta validation under their full names", () => {
  const yaml = read("release-images.yml");
  const line = yaml.match(/^ +(echo "base_service_images=.*")$/m)?.[1];
  assert.ok(line, "the line that writes base_service_images");
  const images = [`${ACCOUNT}/v012-gateway`, `${ACCOUNT}/vexa-runtime`];
  const out = outputsOf(`${line} >> "$GITHUB_OUTPUT"`, { PLAN: JSON.stringify({ base_service_images: images }) });
  assert.ok(!out.base_service_images.includes(ACCOUNT), out.base_service_images);
  const loop = yaml.match(/^ +for name in \$BASE_SERVICE_IMAGES; do\n +(img=.*)$/m)?.[1];
  assert.ok(loop, "the line that puts the account back");
  const back = spawnSync("bash", ["-c", `for name in $BASE_SERVICE_IMAGES; do ${loop}; echo "$img"; done`], {
    encoding: "utf8", env: { ...process.env, BASE_SERVICE_IMAGES: out.base_service_images },
  });
  assert.deepEqual(back.stdout.trim().split("\n"), images);
});
