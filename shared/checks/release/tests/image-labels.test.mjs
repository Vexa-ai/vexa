// Every image a release publishes names the commit it was made from.
// Run: node --test shared/checks/release/tests/image-labels.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "../../tests/test-tree.mjs";
import { fromCandidateMap, LABELS, patiently, readImage } from "../image-labels.mjs";

guardTree();

const WF = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..", ".github", "workflows");
const yaml = readFileSync(join(WF, "release-images.yml"), "utf8");
const jobs = Object.fromEntries(
  [...`${yaml.slice(yaml.indexOf("\njobs:\n") + 6)}\n  end:\n`.matchAll(/\n  ([a-z][a-z0-9-]*):\n([\s\S]*?)(?=\n  [a-z][a-z0-9-]*:\n)/g)].map((m) => [m[1], m[2]]),
);
const needs = (job) => {
  const inline = /\n    needs: (.+)/.exec(`\n${job}`);
  if (inline) return inline[1].replace(/[[\]]/g, "").split(",").map((x) => x.trim());
  return [...(/\n    needs:\n((?:      - .+\n)+)/.exec(`\n${job}`)?.[1] ?? "").matchAll(/- (.+)/g)].map((m) => m[1]);
};

const EXPRESSIONS = {
  action: { revision: "${{ github.sha }}", source: "${{ github.server_url }}/${{ github.repository }}", version: "${{ needs.preflight.outputs.version }}" },
  shell: { revision: "$GITHUB_SHA", source: "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY", version: "$VERSION" },
};

test("every step that makes an image to publish sets the three labels", () => {
  let made = 0;
  for (const [name, job] of Object.entries(jobs)) {
    for (const step of job.split(/\n      - /).slice(1)) {
      if (/^uses: docker\/build-push-action@|\n        uses: docker\/build-push-action@/.test(step)) {
        made += 1;
        const labels = /\n          labels: \|\n((?:            .+\n?)+)/.exec(step)?.[1] ?? "";
        for (const [key, value] of Object.entries(EXPRESSIONS.action)) {
          assert.ok(labels.split("\n").includes(`            ${LABELS[key]}=${value}`), `${name}: ${LABELS[key]} is not ${value}`);
        }
      }
      for (const [, pushed] of step.matchAll(/docker push "?([^"\s]+)/g)) {
        made += 1;
        const command = step.replaceAll("\\\n", " ").split("\n").find((l) => l.includes("docker build") && l.includes(pushed));
        assert.ok(command, `${name}: no docker build of ${pushed} in the step that pushes it`);
        for (const [key, value] of Object.entries(EXPRESSIONS.shell)) {
          assert.ok(command.includes(`--label "${LABELS[key]}=${value}"`), `${name}: ${LABELS[key]} is not ${value}`);
        }
      }
    }
  }
  assert.equal(made, 2, "the matrix and the bot; a new way of making an image needs its labels and this count");
});

test("no job of the workflow checks out another commit than the one the labels name", () => {
  for (const name of ["build", "build-bot", "labels"]) {
    const checkout = jobs[name].split(/\n      - /).find((s) => s.includes("uses: actions/checkout@"));
    assert.doesNotMatch(checkout, /\bref:/, name);
  }
  assert.match(jobs.preflight, /\[ "\$head" = "\$GITHUB_SHA" \] \|\|/);
});

test("no other workflow pushes an image, but the Brain's image of one commit", () => {
  for (const f of readdirSync(WF).filter((n) => /\.ya?ml$/.test(n) && !["release-images.yml", "brain-image.yml"].includes(n))) {
    const code = readFileSync(join(WF, f), "utf8").split("\n").filter((l) => !/^\s*#/.test(l)).join("\n");
    assert.doesNotMatch(code, /docker push |\bpush: true|--push\b/, f);
  }
});

test("the Brain's image of one commit is checked, made, scanned, pushed and read back in that order", () => {
  const steps = readFileSync(join(WF, "brain-image.yml"), "utf8").split(/\n      - /).slice(1);
  const at = (what) => {
    const found = steps.flatMap((s, i) => (s.includes(what) ? [i] : []));
    assert.equal(found.length, 1, what);
    return found[0];
  };
  const order = ["refs/heads/[0-9]+", '[ "$head" = "$GITHUB_SHA" ]', "release-checks-gate.mjs", "version-tag.mjs", "docker build ",
    "uses: aquasecurity/trivy-action@", "uses: docker/login-action@", "docker push ", "image-labels.mjs", ".is_private == false"].map(at);
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  assert.doesNotMatch(steps[at("uses: actions/checkout@")], /\bref:/);
  assert.match(steps[order[2]], /--only fast\.yml,security\.yml,sign-off\.yml /);
  assert.match(steps[order[5]], /exit-code: "1"/);
  for (const i of order.slice(4, 8)) assert.match(steps[i], /if: steps\.tag\.outputs\.state == 'absent'/);
  const make = steps[order[4]].replaceAll("\\\n", " ");
  assert.match(make, /--platform linux\/amd64 --provenance=false --sbom=false /);
  for (const [key, value] of Object.entries({ ...EXPRESSIONS.shell, version: "$GITHUB_SHA" })) {
    assert.ok(make.includes(`--label "${LABELS[key]}=${value}"`), key);
  }
});

test("a push only makes the Brain image's workflow known: every job of it waits for a start by hand", () => {
  const text = readFileSync(join(WF, "brain-image.yml"), "utf8");
  const jobs = text.slice(text.indexOf("\njobs:\n") + 7).split(/\n(?=  [A-Za-z0-9_-]+:\n)/).filter((job) => job.trim());
  assert.ok(jobs.length > 0, "no job was read");
  // On the job itself, so that a push starts no runner: nothing is made, no secret is read, nothing is pushed.
  for (const job of jobs) assert.match(job, /^\n?  [\w-]+:\n    if: github\.event_name == 'workflow_dispatch'\n/);
  assert.match(text, /\non:\n  workflow_dispatch:\n  push:\n    branches: \["\[0-9\]\+\.\[0-9\]\+"\]\n    paths: \[\.github\/workflows\/brain-image\.yml\]\n\n/);
  assert.doesNotMatch(text.slice(0, text.indexOf("\njobs:\n")), /\$\{\{ *secrets\./);
});

test("nothing is validated as a candidate or released before the labels are read back", () => {
  const makers = needs(jobs.labels);
  assert.ok(makers.includes("build") && makers.includes("build-bot"));
  const reaches = (name) => needs(jobs[name]).some((n) => n === "labels" || reaches(n));
  for (const name of ["candidate", "candidate-delta-receipt", "release"]) {
    assert.ok(reaches(name), `${name} does not wait for labels`);
  }
  for (const name of ["candidate-delta-receipt", "candidate"]) {
    assert.match(jobs[name], /needs\.labels\.result == 'success'/, name);
  }
  const alias = jobs["alias-candidate"];
  assert.ok(alias.indexOf("image-labels.mjs --candidate-map") > 0);
  assert.ok(alias.indexOf("image-labels.mjs --candidate-map") < alias.indexOf("Copy descriptors"), "a stable tag moves before the labels are read");
});

const hex = (c) => `sha256:${c.repeat(64)}`;
const WANT = { revision: "a".repeat(40), source: "https://github.com/Vexa-ai/vexa", version: "v0.15.0-rc.1" };
const labels = (over = {}) => Object.fromEntries(Object.entries({ ...WANT, ...over }).filter(([, v]) => v).map(([k, v]) => [LABELS[k], v]));

/** A registry with one image of two platforms; `arm` and `amd` are their labels. */
function registry({ amd = labels(), arm = labels(), single = false, env = [] } = {}) {
  const answers = {
    [`/manifests/${single ? WANT.version : hex("2")}`]: { digest: hex("2"), body: { config: { digest: hex("4") } } },
    [`/manifests/${hex("3")}`]: { digest: hex("3"), body: { config: { digest: hex("5") } } },
    [`/blobs/${hex("4")}`]: { body: { os: "linux", architecture: "amd64", config: { Labels: amd, Env: env } } },
    [`/blobs/${hex("5")}`]: { body: { os: "linux", architecture: "arm64", config: { Labels: arm } } },
  };
  if (!single) {
    answers[`/manifests/${WANT.version}`] = {
      digest: hex("1"),
      body: {
        manifests: [
          { digest: hex("2"), platform: { os: "linux", architecture: "amd64" } },
          { digest: hex("3"), platform: { os: "linux", architecture: "arm64" } },
          { digest: hex("6"), platform: { os: "unknown", architecture: "unknown" }, annotations: { "vnd.docker.reference.type": "attestation-manifest" } },
        ],
      },
    };
  }
  return {
    authBase: "https://auth.invalid", registryBase: "https://registry.invalid", service: "s", username: "u", password: "p",
    fetchImpl: async (url) => {
      const path = new URL(url).pathname;
      if (path === "/token") return Response.json({ token: "t" });
      const answer = Object.entries(answers).find(([suffix]) => path.endsWith(suffix))?.[1];
      return answer ? Response.json(answer.body, { headers: { "docker-content-digest": answer.digest ?? "" } }) : new Response("", { status: 404 });
    },
  };
}
const read = (options, image = "vexaai/vexa-gateway") => readImage({ image, reference: WANT.version, want: WANT, registry: registry(options) });

test("an image whose platforms both carry the labels passes, and its row is that of a candidate map", async () => {
  const { row, faults } = await read();
  assert.deepEqual(faults, []);
  assert.deepEqual(row, {
    digest: hex("1"),
    platforms: ["linux/amd64", "linux/arm64"],
    attestations: true,
    platform_manifests: {
      "linux/amd64": { manifest_digest: hex("2"), config_digest: hex("4") },
      "linux/arm64": { manifest_digest: hex("3"), config_digest: hex("5") },
    },
  });
});

test("the bot is one amd64 image", async () => {
  assert.deepEqual((await read({ single: true }, "vexaai/vexa-bot")).faults, []);
  assert.match((await read({ single: true })).faults.join(), /is linux\/amd64, expected linux\/arm64/);
});

test("with --single the tag is one platform's image, and an index is refused", async () => {
  const one = (options, image) => readImage({ image, reference: WANT.version, want: { ...WANT, single: "linux/amd64" }, registry: registry(options) });
  const { row, faults } = await one({ single: true }, "vexaai/vexa-gateway");
  assert.deepEqual(faults, []);
  assert.deepEqual([row.digest, row.platforms, row.attestations], [hex("2"), ["linux/amd64"], false]);
  assert.match((await one({}, "vexaai/vexa-gateway")).faults.join(), /is an index, expected one linux\/amd64 image/);
});

test("the Brain's image names its commit in BRAIN_BUILD too", async () => {
  const brain = (env) => readImage({ image: "vexaai/vexa-brain", reference: WANT.version, want: { ...WANT, single: "linux/amd64" }, registry: registry({ single: true, env }) });
  assert.deepEqual((await brain(["A=1", `BRAIN_BUILD=${WANT.revision}`])).faults, []);
  assert.match((await brain(["BRAIN_BUILD=dev"])).faults.join(), /BRAIN_BUILD is dev, expected a{40}/);
  assert.match((await brain([])).faults.join(), /BRAIN_BUILD is not set/);
});

test("a label that is absent, or a base image's, on either platform is a fault", async () => {
  for (const [options, said] of [
    [{ arm: null }, /linux\/arm64\): org\.opencontainers\.image\.revision is not set/],
    [{ arm: labels({ revision: undefined }) }, /linux\/arm64\): \S+revision is not set/],
    [{ amd: labels({ revision: "b".repeat(40) }) }, /linux\/amd64\): \S+revision is b{40}, expected a{40}/],
    [{ amd: labels({ version: "24.04" }) }, /version is 24\.04/],
    [{ amd: labels({ source: "https://github.com/astral-sh/uv" }) }, /source is https:\/\/github\.com\/astral-sh\/uv/],
  ]) {
    assert.match((await read(options)).faults.join("\n"), said);
  }
});

test("a candidate map's images are read by digest, a repaired one against its own build", () => {
  const map = {
    build_source: "a".repeat(40), candidate_tag: "v0.15.0-rc.1",
    images: { one: { digest: hex("1") }, two: { digest: hex("2"), build_source: "b".repeat(40), candidate_tag: "v0.15.0-rc.2" } },
  };
  assert.deepEqual(fromCandidateMap(map, "s"), [
    { image: "one", reference: hex("1"), want: { revision: "a".repeat(40), version: "v0.15.0-rc.1", source: "s" } },
    { image: "two", reference: hex("2"), want: { revision: "b".repeat(40), version: "v0.15.0-rc.2", source: "s" } },
  ]);
});

test("a rate limit is waited out, a wrong answer is not", async () => {
  const slept = [];
  const sleep = async (s) => { slept.push(s); };
  let calls = 0;
  const twice = async () => { calls += 1; if (calls < 3) throw Object.assign(new Error("429"), { kind: "quota" }); return "ok"; };
  assert.equal(await patiently(twice, [1, 2, 3], sleep), "ok");
  assert.deepEqual(slept, [1, 2]);
  await assert.rejects(patiently(async () => { throw Object.assign(new Error("no"), { kind: "registry" }); }, [1], sleep), /no/);
  assert.deepEqual(slept, [1, 2]);
});
