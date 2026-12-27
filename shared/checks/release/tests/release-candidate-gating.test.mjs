// Gating controls for release-candidate's `resolve` job (#1237).
//
// `release-images` concluded FAILURE on every successful rc freeze because the nested
// `candidate / resolve` leg pinned the sha256 of a candidate map that cannot exist until that
// very build publishes the images. These tests hold the repaired gating in place from both
// sides:
//
//   fail-closed   an unreviewed version still fails when the version is stable, or when a
//                 committed map already names it
//   fail-open     ONLY in the freeze window — a prerelease, no reviewed arm,
//                 no committed map naming it — and the deferral is VISIBLE
//
// The decision block is bash embedded in YAML, so these tests EXECUTE it rather than
// pattern-matching it: the step body is lifted out of the workflow and run under bash with the
// inputs GitHub Actions would supply. A regex suite would pass on a gate that no longer gates.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import test from "node:test";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const CANDIDATE_WORKFLOW = new URL(
  "../../../../.github/workflows/release-candidate.yml",
  import.meta.url,
);
const IMAGES_WORKFLOW = new URL(
  "../../../../.github/workflows/release-images.yml",
  import.meta.url,
);

const candidateYaml = readFileSync(CANDIDATE_WORKFLOW, "utf8");
const imagesYaml = readFileSync(IMAGES_WORKFLOW, "utf8");
const publishYaml = readFileSync(
  new URL("../../../../.github/workflows/release-publish.yml", import.meta.url), "utf8",
);

const IDENTITY_STEP = "Resolve the packet-bound candidate-map identity";

/** Lift a step's `run: |` body out of a workflow file, dedented to column 0. */
function extractRunBlock(yaml, stepName) {
  const lines = yaml.split("\n");
  const start = lines.findIndex((line) => line.trim() === `- name: ${stepName}`);
  assert.ok(start >= 0, `step not found: ${stepName}`);
  let cursor = start;
  while (cursor < lines.length && !/^\s*run: \|\s*$/.test(lines[cursor])) cursor += 1;
  assert.ok(cursor < lines.length, `step has no literal run block: ${stepName}`);
  const bodyIndent = lines[cursor].search(/\S/) + 2;
  const body = [];
  for (let index = cursor + 1; index < lines.length; index += 1) {
    const line = lines[index];
    if (line.trim() === "") {
      body.push("");
      continue;
    }
    if (line.search(/\S/) < bodyIndent) break;
    body.push(line.slice(bodyIndent));
  }
  return body.join("\n");
}

const identityScript = extractRunBlock(candidateYaml, IDENTITY_STEP);

/**
 * Run the identity gate exactly as the runner would: a temp workdir standing in for the
 * checkout, `$GITHUB_ENV` / `$GITHUB_OUTPUT` as real files, the step's env as GitHub renders it.
 */
function runIdentityGate(t, { version, prerelease, map = null }) {
  const dir = mkdtempSync(join(tmpdir(), "release-candidate-gate-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));

  if (map) {
    const base = version.replace(/^v/, "").split("-")[0];
    mkdirSync(join(dir, "shared/docs/releases", `v${base}`), { recursive: true });
    writeFileSync(
      join(dir, "shared/docs/releases", `v${base}`, "candidate-images.json"),
      JSON.stringify(map, null, 2),
    );
  }

  const githubEnv = join(dir, "github.env");
  const githubOutput = join(dir, "github.output");
  writeFileSync(githubEnv, "");
  writeFileSync(githubOutput, "");

  const result = spawnSync("bash", ["-c", identityScript], {
    cwd: dir,
    encoding: "utf8",
    env: {
      ...process.env,
      VERSION: version,
      PRERELEASE: String(prerelease),
      GITHUB_ENV: githubEnv,
      GITHUB_OUTPUT: githubOutput,
    },
  });

  const parse = (file) =>
    Object.fromEntries(
      readFileSync(file, "utf8")
        .split("\n")
        .filter(Boolean)
        .map((line) => {
          const at = line.indexOf("=");
          return [line.slice(0, at), line.slice(at + 1)];
        }),
    );

  return {
    status: result.status,
    stdout: result.stdout ?? "",
    stderr: result.stderr ?? "",
    outputs: parse(githubOutput),
    exported: parse(githubEnv),
  };
}

const mapFor = (candidateTag, stableTag) => ({
  schema_version: 1,
  release: stableTag,
  stable_tag: stableTag,
  candidate_tag: candidateTag,
});

// ── the freeze window: the only shape allowed to defer ─────────────────────────────────────────

test("a freeze build of an unreviewed rc no longer fails — identity is deferred, not asserted", (t) => {
  const run = runIdentityGate(t, {
    version: "v0.12.23-rc.22",
    prerelease: true,
  });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.equal(run.outputs.enforce, "false");
  assert.match(run.stdout, /identity verification deferred/i);
});

test("a stale map naming an EARLIER candidate does not make the new candidate's identity knowable", (t) => {
  // The exact rc.22-after-rc.21 shape: shared/docs/releases/v0.12.23/candidate-images.json exists on the
  // branch, but it describes rc.20. Treating "a map file exists" as "identity is knowable"
  // would reproduce #1237 one commit later.
  const run = runIdentityGate(t, {
    version: "v0.12.23-rc.22",
    prerelease: true,
    map: mapFor("v0.12.23-rc.21", "v0.12.23"),
  });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.equal(run.outputs.enforce, "false");
});

// ── everything else still fails closed ─────────────────────────────────────────────────────────

test("a stable version with no reviewed identity still fails closed", (t) => {
  const run = runIdentityGate(t, {
    version: "v0.12.24",
    prerelease: false,
  });
  assert.notEqual(run.status, 0);
  assert.match(run.stdout, /has no reviewed, packet-bound candidate-map identity/);
  assert.match(run.stdout, /stable version/);
});

test("a committed map that NAMES this candidate makes identity knowable — unreviewed fails closed", (t) => {
  const run = runIdentityGate(t, {
    version: "v0.12.23-rc.22",
    prerelease: true,
    map: mapFor("v0.12.23-rc.22", "v0.12.23"),
  });
  assert.notEqual(run.status, 0);
  assert.match(run.stdout, /has no reviewed, packet-bound candidate-map identity/);
  assert.match(run.stdout, /already names v0\.12\.23-rc\.22/);
});

test("a committed map whose STABLE tag is this version fails closed when unreviewed", (t) => {
  const run = runIdentityGate(t, {
    version: "v0.12.24",
    prerelease: false,
    map: mapFor("v0.12.24-rc.1", "v0.12.24"),
  });
  assert.notEqual(run.status, 0);
  assert.match(run.stdout, /has no reviewed, packet-bound candidate-map identity/);
});

// ── the reviewed path is untouched ─────────────────────────────────────────────────────────────

test("a reviewed version enforces and hands the pinned packet identity to the validator", (t) => {
  const run = runIdentityGate(t, {
    version: "v0.12.23-rc.21",
    prerelease: true,
  });
  assert.equal(run.status, 0, run.stdout + run.stderr);
  assert.equal(run.outputs.enforce, "true");
  assert.deepEqual(run.exported, {
    CANDIDATE_MAP: "shared/docs/releases/v0.12.23/candidate-images.json",
    EXPECTED_MAP_STABLE_TAG: "v0.12.23",
    EXPECTED_MAP_SHA256:
      "c5a310465b9005573c9fef79534e34a7822447d6c7004f24271ed59df61fe2a6",
    EXPECTED_TOP_DESCRIPTORS: "10",
    EXPECTED_PLATFORM_IDENTITIES: "19",
  });
});

test("the pinned resolve arms match the committed candidate maps they claim", () => {
  const arms = [...candidateYaml.matchAll(
    /CANDIDATE_MAP=(\S+)\n\s+EXPECTED_MAP_STABLE_TAG=(\S+)\n\s+EXPECTED_MAP_SHA256=([0-9a-f]{64})/g,
  )];
  assert.ok(arms.length >= 2, "expected the reviewed-identity table to hold pinned arms");
  for (const [, mapPath, stableTag] of arms) {
    const map = JSON.parse(
      readFileSync(new URL(`../../../../${mapPath}`, import.meta.url), "utf8"),
    );
    assert.equal(map.stable_tag, stableTag, mapPath);
  }
});

// ── the deferral must be visible, and the floor must be unconditional ──────────────────────────

test("the deferral is announced as a notice AND written to the run summary", () => {
  const deferral = extractRunBlock(candidateYaml, "Identity verification deferred — say so, loudly");
  assert.match(deferral, /::notice title=candidate-map identity DEFERRED::/);
  assert.match(deferral, /GITHUB_STEP_SUMMARY/);
  assert.match(deferral, /standalone/);
});

test("the guarantee block renders the deferral instead of claiming a proof it does not have", () => {
  assert.match(candidateYaml, /R_MAP_IDENTITY: \$\{\{ needs\.resolve\.outputs\.identity_verified \}\}/);
  assert.match(candidateYaml, /map_identity\(\) \{[\s\S]*DEFERRED[\s\S]*\}/);
  assert.match(
    candidateYaml,
    /Every artifact users pull is the artifact we proved \| \$\(m "\$R_RESOLVE"\) manifests resolve\$\(map_identity\)/,
  );
});

test("the version-agnostic manifest floor runs on EVERY version, reviewed or not", () => {
  // #949 replaced this floor with the version-pinned map check; #1237 restored it. It is what
  // makes a deferred identity check safe, so it must never acquire an `if:`.
  const step = candidateYaml.match(
    /- name: Every published manifest resolves and carries required platforms\n([\s\S]*?)\n {6}- (?:name|uses):/,
  );
  assert.ok(step, "the always-on manifest floor is missing from resolve");
  assert.doesNotMatch(step[1].split("run: |")[0], /^\s+if:/m);
  assert.match(step[1], /missing required platform manifest\(s\)/);
  assert.match(step[1], /for img in \$ALL_IMAGES/);
});

test("the identity check is the only thing the freeze path may skip", () => {
  const resolveJob = candidateYaml.match(/\n {2}resolve:\n([\s\S]*?)\n {2}# ─/)[1];
  const conditional = [...resolveJob.matchAll(/^ {6}- name: (.+)\n(?: {8}.+\n)*? {8}if: (.+)$/gm)]
    .map(([, name]) => name);
  assert.deepEqual(conditional, [
    "Every frozen descriptor resolves through authenticated registry reads",
    "Identity verification deferred — say so, loudly",
  ]);
});

// ── release-publish stays fully fail-closed, on its own table ──────────────────────────────

test("release-publish keeps its own reviewed map identity, fail-closed on unknown versions", () => {
  const publishJob = publishYaml.slice(publishYaml.indexOf("\n  publish:"), publishYaml.indexOf("\n  release:"));
  assert.match(publishJob, /has no reviewed stable-promotion map identity[\s\S]*?exit 1/);
  assert.match(publishJob, /--expected-map-sha256 "\$EXPECTED_MAP_SHA256"/);
  assert.match(publishJob, /--candidate-map "shared\/docs\/releases\/\$VERSION\/candidate-images\.json"/);
  assert.match(publishJob, /environment: release-promote/);
  assert.match(publishJob, /needs: \[checks, witness, candidate\]/);
});

test("release-publish takes a stable version only", () => {
  const body = extractRunBlock(publishYaml, "A stable version?");
  const run = (VERSION) => spawnSync("bash", ["-c", body], { env: { ...process.env, VERSION } }).status;
  assert.equal(run("v0.15.0"), 0);
  for (const bad of ["v0.15.0-rc.1", "0.15.0", "v0.15", "v0.15.0; true", ""]) assert.notEqual(run(bad), 0, bad);
});

test("release-publish goes back to a released 0.12 version by name, and holds every other one to its checks", (t) => {
  const body = extractRunBlock(publishYaml, "The full run, security and sign-off are green on the tagged commit");
  const dir = mkdtempSync(join(tmpdir(), "release-publish-checks-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const stub = (name, text) => writeFileSync(join(dir, name), `#!/bin/sh\n${text}\n`, { mode: 0o755 });
  stub("git", "echo 0123456789012345678901234567890123456789");
  const run = (VERSION, { release = "echo false", gate = 1 } = {}) => {
    stub("gh", release);
    stub("node", `echo gate-asked; exit ${gate}`);
    const out = join(dir, "out");
    writeFileSync(out, "");
    const r = spawnSync("bash", ["-c", body], {
      encoding: "utf8",
      env: { ...process.env, PATH: `${dir}:${process.env.PATH}`, VERSION, GITHUB_REPOSITORY: "o/r", GITHUB_OUTPUT: out, GITHUB_STEP_SUMMARY: join(dir, "summary") },
    });
    return { status: r.status, asked: r.stdout.includes("gate-asked"), out: readFileSync(out, "utf8").trim() };
  };
  const publishJob = publishYaml.slice(publishYaml.indexOf("\n  publish:"), publishYaml.indexOf("\n  release:"));
  for (const v of ["v0.12.18", "v0.12.23", "v0.12.27", "v0.12.28"]) {
    assert.deepEqual(run(v), { status: 0, asked: false, out: "released_before=true" }, v);
    assert.ok(publishJob.includes(`\n            ${v})\n`), `${v} has no pinned map`);
  }
  assert.notEqual(run("v0.12.28", { release: "echo true" }).status, 0, "a draft is not a released version");
  assert.notEqual(run("v0.12.28", { release: "exit 1" }).status, 0, "no release at all");
  for (const v of ["v0.12.29", "v0.12.280", "v0.13.1", "v0.15.0"]) {
    assert.deepEqual(run(v), { status: 1, asked: true, out: "released_before=false" }, v);
  }
  assert.deepEqual(run("v0.15.0", { gate: 0 }), { status: 0, asked: true, out: "released_before=false" });
  // Only a listed version may skip the candidate, and its GitHub release is left alone.
  assert.match(publishJob, /needs\.candidate\.result == 'skipped' && needs\.checks\.outputs\.released_before == 'true'/);
  assert.match(publishYaml.slice(publishYaml.indexOf("\n  release:")), /released_before == 'false'/);
});

test("release-publish's readback counts the pinned map's own population, never a constant", () => {
  // v0.12.28's aliases all moved, then the readback failed: it asserted 10 top descriptors / 19
  // platform identities against an eleven-image map.
  assert.doesNotMatch(publishYaml, /--expected-top-descriptors \d/);
  assert.doesNotMatch(publishYaml, /--expected-platform-identities \d/);
  assert.match(publishYaml, /MAP_TOP="\$\(jq '\.images \| length' "\$MAP_FILE"\)"/);
  assert.match(publishYaml, /--expected-top-descriptors "\$MAP_TOP"/);
  assert.match(publishYaml, /--expected-platform-identities "\$MAP_PLATFORMS"/);
});

test("nothing is pushed to the registry before gates, security and sign-off are green", () => {
  const job = (name) => imagesYaml.match(new RegExp(`\\n  ${name}:\\n([\\s\\S]*?)(?=\\n  [a-z][a-z0-9-]*:\\n|$)`))?.[1] ?? "";
  assert.match(job("checks"), /release-checks-gate\.mjs/);
  const needs = (name) => {
    const m = /\n    needs: (.+)/.exec("\n" + job(name));
    return m ? m[1].replace(/[[\]]/g, "").split(",").map((x) => x.trim()) : [];
  };
  const reaches = (name) => needs(name).some((n) => n === "checks" || reaches(n));
  for (const name of ["build", "build-bot", "alias-candidate", "release"]) {
    assert.ok(job(name), `no job ${name}`);
    assert.ok(reaches(name), `${name} does not wait for checks`);
    assert.doesNotMatch(job(name), /^    if: always\(\)\s*$/m, `${name} would run after red checks`);
  }
});

test("stable-tag aliasing still proves the packet map before any tag moves", () => {
  // release-images' alias-candidate job is the other place a candidate becomes a stable tag.
  // It must keep refusing on any drift from the committed map.
  assert.match(imagesYaml, /node shared\/checks\/release\/candidate-image-map\.mjs check "\$MAP" "\$VERSION"/);
  assert.match(imagesYaml, /version-tag\.mjs --version "\$VERSION" --digest "\$digest" "\$image"/);
  assert.match(imagesYaml, /readback \$readback != witnessed \$digest/);
  assert.match(imagesYaml, /if: needs\.preflight\.outputs\.reuse_candidate == 'true'/);
});

test("the freeze build hands off to release-candidate, and moves no public tag", () => {
  assert.match(imagesYaml, /uses: \.\/\.github\/workflows\/release-candidate\.yml/);
  assert.doesNotMatch(imagesYaml, /registry-manifest-alias\.mjs/);
  assert.doesNotMatch(candidateYaml, /registry-manifest-alias\.mjs/);
});

test("only a 0.12 version moves :v012, and a later one is read back under its own tag", (t) => {
  const body = extractRunBlock(publishYaml, "Manifest-preserving promotion and exact readback");
  const dir = mkdtempSync(join(tmpdir(), "release-publish-tags-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const calls = join(dir, "calls");
  writeFileSync(join(dir, "node"), `#!/bin/sh\necho "$@" >> "${calls}"\n`, { mode: 0o755 });
  const publish = (version, latest) => {
    mkdirSync(join(dir, "shared/docs/releases", version), { recursive: true });
    writeFileSync(join(dir, "shared/docs/releases", version, "candidate-images.json"),
      JSON.stringify({ images: { "vexaai/vexa-bot": { platforms: ["a"] }, "vexaai/vexa-lite": { platforms: ["a", "b"] } } }));
    writeFileSync(calls, "");
    // the version stands in the place of a reviewed one
    const run = spawnSync("bash", ["-c", body.replace("v0.12.18)", `${version})`)], { cwd: dir, encoding: "utf8",
      env: { ...process.env, PATH: `${dir}${delimiter}${process.env.PATH}`, VERSION: version, PROMOTE_LATEST: String(latest), PROMOTE_REPOSITORY: "all" } });
    assert.equal(run.status, 0, run.stderr);
    const said = readFileSync(calls, "utf8");
    return { moved: [...said.matchAll(/--repository (\S+) .*--target-tag (\S+)/g)].map((m) => `${m[1]}:${m[2]}`), read: /validate\.mjs .*--tag (\S+)/.exec(said)?.[1] };
  };
  assert.deepEqual(publish("v0.12.18", false), { moved: ["vexaai/vexa-bot:v012", "vexaai/vexa-lite:v012"], read: "v012" });
  assert.deepEqual(publish("v1.2.3", false), { moved: [], read: "v1.2.3" });
  assert.deepEqual(publish("v1.2.3", true), { moved: ["vexaai/vexa-lite:latest"], read: "v1.2.3" });
});
