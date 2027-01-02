import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import {
  PROD_DEPLOYED_IMAGES,
  REQUIRED_IMAGES,
  FLOWS_IMAGE,
  CREDENTIAL_BROKER_IMAGE,
  CURRENT_SCHEMA_VERSION,
  CURRENT_REQUIRED_IMAGES,
  requiredImagesFor,
  BUILD_MATRIX_BY_IMAGE,
  RUNTIME_INPUTS_BY_IMAGE,
  assertNoRuntimeInputDrift,
  candidateBuildPlan,
  candidateBuildPlanFromChangedImages,
  candidateInputDrift,
  validateCandidateMap,
} from "../candidate-image-map.mjs";
import { guardTree } from "../../tests/test-tree.mjs";

guardTree();

const digest = (n) => `sha256:${n.repeat(64)}`;

function validMap() {
  return {
    schema_version: 1,
    release: "v0.12.18",
    stable_tag: "v0.12.18",
    candidate_tag: "v0.12.18-260723.stage2",
    build_source: "1".repeat(40),
    validation_source: "2".repeat(40),
    build_run: "https://github.com/Vexa-ai/vexa/actions/runs/30033899550",
    validation_run: "https://github.com/Vexa-ai/vexa/actions/runs/30036135103",
    images: Object.fromEntries(REQUIRED_IMAGES.map((image, index) => [
      image,
      {
        class: PROD_DEPLOYED_IMAGES.has(image) ? "prod_deployed" : "oss_only",
        digest: digest(((index + 1) % 10).toString()),
        platforms: image === "vexaai/vexa-bot"
          ? ["linux/amd64"]
          : ["linux/amd64", "linux/arm64"],
        platform_manifests: Object.fromEntries(
          (image === "vexaai/vexa-bot"
            ? ["linux/amd64"]
            : ["linux/amd64", "linux/arm64"]).map((platform, platformIndex) => [
              platform,
              {
                manifest_digest: digest(((index + platformIndex + 2) % 10).toString()),
                config_digest: digest(((index + platformIndex + 4) % 10).toString()),
              },
            ]),
        ),
        attestations: image !== "vexaai/vexa-bot",
        evidence: "exact candidate validation receipt",
      },
    ])),
  };
}

test("accepts the exact candidate set", () => {
  assert.equal(validateCandidateMap(validMap(), "v0.12.18").release, "v0.12.18");
});

test("v0.12.23 bootstrap packet freezes build identity without claiming validation", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.23/candidate-images.bootstrap.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "a993d466d3aa083dafde3e882375b70d1e1c95120af5f2dc542c856c8e80039f",
  );
  const map = JSON.parse(raw);
  assert.equal(map.packet_state, "bootstrap");
  assert.equal(map.release, "v0.12.23");
  assert.equal(map.stable_tag, "v0.12.23");
  assert.equal(map.candidate_tag, "v0.12.23-rc.10");
  assert.equal(map.validation_source, undefined);
  assert.equal(map.validation_run, undefined);
  assert.equal(Object.keys(map.images).length, 10);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    19,
  );
});

test("v0.12.23 canonical packet freezes the rc.21 train candidate", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.23/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "c5a310465b9005573c9fef79534e34a7822447d6c7004f24271ed59df61fe2a6",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.12.23");
  assert.equal(map.candidate_tag, "v0.12.23-rc.21");
  assert.equal(map.build_source, "2dec308224155586f24906a7a4d6241ff18392cb");
  assert.equal(
    map.build_run,
    "https://github.com/Vexa-ai/vexa/actions/runs/32185449851",
  );
  assert.equal(
    map.validation_run,
    "https://github.com/Vexa-ai/vexa/actions/runs/32188980106",
  );
  assert.equal(
    map.images["vexaai/vexa-bot"].digest,
    "sha256:2bd879c61cb24f3e20d698ded475f565ebfb4f07f2bf842d1ebf0299e9814314",
  );
  assert.equal(
    map.images["vexaai/vexa-lite"].digest,
    "sha256:bb382b2031c4040c3121c421580d3af7d9c6a94581079d30b01d2622586df524",
  );
  assert.equal(Object.keys(map.images).length, 10);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    19,
  );
});

test("schema 2 names the flows image as the eleventh; schema 1 stays ten", () => {
  const ten = validMap();
  assert.equal(requiredImagesFor(ten).length, 10);
  assert.throws(() => validateCandidateMap({ ...ten, schema_version: 2 }), /image set mismatch/);
  const eleven = validMap();
  eleven.schema_version = 2;
  eleven.images[FLOWS_IMAGE] = {
    ...eleven.images["vexaai/v012-mcp"],
    digest: "sha256:" + "f".repeat(64),
  };
  const map = validateCandidateMap(eleven, eleven.release);
  assert.equal(requiredImagesFor(map).length, 11);
  assert.equal(Object.keys(map.images).length, 11);
  assert.equal(map.images[FLOWS_IMAGE].class, "oss_only");
  assert.throws(() => validateCandidateMap({ ...eleven, schema_version: 1 }), /image set mismatch/);
  const plan = candidateBuildPlan(null);
  assert.equal(plan.mode, "full");
  assert.equal(plan.changed_images.length, CURRENT_REQUIRED_IMAGES.length);
  assert.equal(plan.build_matrix.some((row) => row.name === "flows"), false);
});

test("schema 3 names the credential broker as the twelfth; schema 2 stays eleven", () => {
  assert.equal(CURRENT_SCHEMA_VERSION, 6);
  const eleven = validMap();
  eleven.schema_version = 2;
  eleven.images[FLOWS_IMAGE] = { ...eleven.images["vexaai/v012-mcp"], digest: "sha256:" + "f".repeat(64) };
  assert.throws(() => validateCandidateMap({ ...eleven, schema_version: 3 }), /image set mismatch/);
  const twelve = structuredClone(eleven);
  twelve.schema_version = 3;
  twelve.images[CREDENTIAL_BROKER_IMAGE] = { ...eleven.images["vexaai/v012-mcp"], digest: "sha256:" + "e".repeat(64) };
  const map = validateCandidateMap(twelve, twelve.release);
  assert.equal(requiredImagesFor(map).length, 12);
  assert.equal(map.images[CREDENTIAL_BROKER_IMAGE].class, "oss_only");
  assert.throws(() => validateCandidateMap({ ...twelve, schema_version: 2 }), /image set mismatch/);
  assert.throws(() => validateCandidateMap({ ...twelve, schema_version: 4 }), /image set mismatch/);
  assert.throws(() => validateCandidateMap({ ...twelve, schema_version: 7 }), /schema_version must be 1, 2, 3, 4, 5 or 6/);
  const plan = candidateBuildPlan(null);
  assert.equal(plan.changed_images.length, 10);
  assert.deepEqual(plan.build_matrix.find((row) => row.name === "credential-broker"), {
    name: "credential-broker",
    repository: "vexa-credential-broker",
    legacy_repository: "v012-credential-broker",
    context: "broker",
    dockerfile: "broker/Dockerfile",
  });
  assert.deepEqual(RUNTIME_INPUTS_BY_IMAGE[CREDENTIAL_BROKER_IMAGE], ["broker"]);
});

test("schema 4 renames the same twelve to vexaai/vexa-<service>; schema 3 keeps the v012- names", () => {
  const legacy = requiredImagesFor({ schema_version: 3 });
  const current = requiredImagesFor({ schema_version: 4 });
  assert.equal(current.length, 12);
  assert.deepEqual(current, legacy.map((i) => i.replace("vexaai/v012-", "vexaai/vexa-")));
  assert.equal(current.some((i) => i.includes("v012-")), false);
  const twelve = validMap();
  twelve.schema_version = 4;
  twelve.images = Object.fromEntries(Object.entries(twelve.images)
    .map(([k, v]) => [k.replace("vexaai/v012-", "vexaai/vexa-"), v]));
  for (const i of ["vexaai/vexa-flows", "vexaai/vexa-credential-broker"]) {
    twelve.images[i] = { ...twelve.images["vexaai/vexa-mcp"], digest: "sha256:" + "e".repeat(64) };
  }
  const map = validateCandidateMap(twelve, twelve.release);
  assert.equal(map.images["vexaai/vexa-gateway"].class, "prod_deployed");
  assert.deepEqual(RUNTIME_INPUTS_BY_IMAGE["vexaai/vexa-mcp"], RUNTIME_INPUTS_BY_IMAGE["vexaai/v012-mcp"]);
});

test("schema 6 adds the Brain's core image, made from brain/ and given its commit; schema 5 stays without it", () => {
  const five = requiredImagesFor({ schema_version: 5 });
  assert.equal(five.includes("vexaai/vexa-brain"), false);
  assert.deepEqual(requiredImagesFor({ schema_version: 6 }), [...five, "vexaai/vexa-brain"]);
  assert.deepEqual(candidateBuildPlan(null).build_matrix.find((row) => row.name === "brain"), {
    name: "brain", repository: "vexa-brain", context: "brain", dockerfile: "brain/shared/deploy/images/Dockerfile", revision_arg: "BRAIN_BUILD",
  });
  const dockerfile = readFileSync(new URL("../../../../brain/shared/deploy/images/Dockerfile", import.meta.url), "utf8");
  assert.match(dockerfile, /^ARG BRAIN_BUILD=/m);
  assert.match(dockerfile, /^ENV (.* )?BRAIN_BUILD=\$BRAIN_BUILD( |$)/m, "the image keeps the commit where image-labels.mjs reads it");
  const inputs = RUNTIME_INPUTS_BY_IMAGE["vexaai/vexa-brain"];
  const copied = [...dockerfile.matchAll(/^COPY (?!--from)(.+)$/gm)].flatMap((m) => m[1].split(/\s+/).slice(0, -1));
  assert.ok(copied.length > 8, "the Dockerfile was not read");
  assert.deepEqual(copied.filter((path) => !inputs.some((input) => `brain/${path}`.startsWith(`${input}/`))), []);
});

test("refuses a missing image", () => {
  const doc = validMap();
  delete doc.images["vexaai/v012-runtime"];
  assert.throws(() => validateCandidateMap(doc), /image set mismatch/);
});

test("refuses a truncated digest and platform overclaim", () => {
  const doc = validMap();
  doc.images["vexaai/vexa-bot"].digest = "sha256:1234";
  assert.throws(() => validateCandidateMap(doc), /invalid digest/);

  const second = validMap();
  second.images["vexaai/vexa-bot"].platforms.push("linux/arm64");
  assert.throws(() => validateCandidateMap(second), /platforms/);
});

test("refuses a class mismatch or incomplete platform identity", () => {
  const wrongClass = validMap();
  wrongClass.images["vexaai/v012-runtime"].class = "oss_only";
  assert.throws(() => validateCandidateMap(wrongClass), /class/);

  const missingPlatform = validMap();
  delete missingPlatform.images["vexaai/v012-runtime"].platform_manifests["linux/arm64"];
  assert.throws(() => validateCandidateMap(missingPlatform), /platform_manifests/);

  const invalidConfig = validMap();
  invalidConfig.images["vexaai/vexa-bot"]
    .platform_manifests["linux/amd64"].config_digest = "sha256:1234";
  assert.throws(() => validateCandidateMap(invalidConfig), /invalid config digest/);
});

test("requires a complete per-image candidate override", () => {
  const incomplete = validMap();
  incomplete.images["vexaai/vexa-bot"].candidate_tag = "v0.12.18-260724.stage3";
  assert.throws(() => validateCandidateMap(incomplete), /candidate override must define/);

  const complete = validMap();
  Object.assign(complete.images["vexaai/vexa-bot"], {
    candidate_tag: "v0.12.18-260724.stage3",
    build_source: "3".repeat(40),
    validation_source: "4".repeat(40),
    validation_run: "https://github.com/Vexa-ai/vexa/actions/runs/30070000000",
  });
  assert.doesNotThrow(() => validateCandidateMap(complete));
});

test("every root-context image tracks the ignore file that shapes its inputs", () => {
  for (const image of [
    "vexaai/v012-agent-worker",
    "vexaai/v012-agent-api",
    "vexaai/v012-meeting-api",
    "vexaai/vexa-bot",
  ]) {
    assert.ok(RUNTIME_INPUTS_BY_IMAGE[image].includes(".dockerignore"), image);
  }
  assert.ok(
    RUNTIME_INPUTS_BY_IMAGE["vexaai/vexa-lite"]
      .includes("meetings/shared/deploy/lite"),
    "Lite input set carries Dockerfile.lite.dockerignore through meetings/shared/deploy/lite",
  );
});

test("a root .dockerignore-only change invalidates every affected candidate", (t) => {
  const repo = mkdtempSync(join(tmpdir(), "candidate-map-drift-"));
  t.after(() => rmSync(repo, { recursive: true, force: true }));
  const git = (...args) => execFileSync("git", args, { cwd: repo, encoding: "utf8" }).trim();

  git("init", "--quiet");
  git("config", "user.name", "Candidate Map Test");
  git("config", "user.email", "candidate-map-test@vexa.invalid");
  writeFileSync(join(repo, ".dockerignore"), "node_modules\n");
  git("add", ".dockerignore");
  git("commit", "--quiet", "-m", "base");
  const buildSource = git("rev-parse", "HEAD");

  writeFileSync(join(repo, ".dockerignore"), "node_modules\n*.tmp\n");
  git("add", ".dockerignore");
  git("commit", "--quiet", "-m", "change build context");
  const head = git("rev-parse", "HEAD");

  const doc = validMap();
  doc.build_source = buildSource;
  assert.deepEqual(candidateInputDrift(doc, head, repo), [
    "vexaai/v012-admin-api: .dockerignore",
    "vexaai/v012-runtime: .dockerignore",
    "vexaai/v012-agent-worker: .dockerignore",
    "vexaai/v012-agent-api: .dockerignore",
    "vexaai/v012-meeting-api: .dockerignore",
    "vexaai/v012-gateway: .dockerignore",
    "vexaai/vexa-bot: .dockerignore",
  ]);
});

test("the replacement build plan is bounded to Bot and Lite", () => {
  const doc = validMap();
  const plan = candidateBuildPlanFromChangedImages(doc, [
    "vexaai/vexa-bot",
    "vexaai/vexa-lite",
  ]);
  assert.equal(plan.mode, "bot-lite-delta");
  assert.deepEqual(plan.changed_images, [
    "vexaai/vexa-bot",
    "vexaai/vexa-lite",
  ]);
  assert.deepEqual(plan.build_matrix.map(({ repository }) => repository), [
    "vexa-lite",
  ]);
  assert.equal(JSON.stringify(plan.build_matrix).includes("vexaai"), false);
  assert.equal(plan.build_bot, true);
  assert.equal(plan.base_candidate_tag, doc.candidate_tag);
});

test("the delta leg runs the base candidate's stack under the names that candidate was frozen with", () => {
  // A schema 1-3 base was published as vexaai/v012-<service>; only schema 4 carries vexa- names.
  const legacyBase = candidateBuildPlanFromChangedImages(validMap(), ["vexaai/vexa-bot", "vexaai/vexa-lite"]);
  assert.ok(legacyBase.base_service_images.length > 0);
  for (const image of legacyBase.base_service_images) assert.match(image, /^vexaai\/v012-/);
  const v4 = { ...validMap(), schema_version: 4 };
  const renamedBase = candidateBuildPlanFromChangedImages(v4, ["vexaai/vexa-bot", "vexaai/vexa-lite"]);
  for (const image of renamedBase.base_service_images) assert.match(image, /^vexaai\/vexa-/);
  assert.deepEqual(candidateBuildPlanFromChangedImages(null, CURRENT_REQUIRED_IMAGES).base_service_images, []);
  const workflow = readFileSync(new URL("../../../../.github/workflows/release-images.yml", import.meta.url), "utf8");
  const leg = workflow.match(/\n  validate-bot-delta:[\s\S]*?\n  validate-lite-delta-amd64:/)?.[0] ?? "";
  assert.match(leg, /BASE_SERVICE_IMAGES/, "the leg pulls the base map's own names");
  assert.doesNotMatch(leg, /image-names\.mjs service-images/, "not today's names regardless of the base schema");
});

test("release-images consumes the planner's dynamic matrix instead of a literal fan-out", () => {
  assert.deepEqual(
    Object.keys(BUILD_MATRIX_BY_IMAGE).filter((image) => !image.startsWith("vexaai/v012-")).sort(),
    CURRENT_REQUIRED_IMAGES.filter((image) => image !== "vexaai/vexa-bot").sort(),
  );
  const workflow = readFileSync(
    new URL("../../../../.github/workflows/release-images.yml", import.meta.url),
    "utf8",
  );
  assert.match(
    workflow,
    /include: \$\{\{ fromJSON\(needs\.preflight\.outputs\.build_matrix\) \}\}/,
  );
  assert.match(
    workflow,
    /Candidate provenance compares against the witnessed build commit[\s\S]*fetch-depth: 0/,
  );
  assert.match(
    workflow,
    /needs\.preflight\.outputs\.build_bot == 'true'/,
  );
  assert.match(
    workflow,
    /needs\.preflight\.outputs\.build_mode == 'bot-lite-delta'/,
  );
  assert.match(
    workflow,
    /node shared\/checks\/release\/dockerhub-tag-audit\.mjs[\s\S]*--target "\$VERSION"/,
  );
  assert.match(
    workflow,
    /RELEASE="v\$\{VERSION#v\}"[\s\S]*RELEASE="\$\{RELEASE%%-\*\}"[\s\S]*--arg release "\$RELEASE"/,
  );
  assert.doesNotMatch(workflow, /--arg release "v0\.12\.18"/);
  assert.doesNotMatch(
    workflow.match(/outputs:[\s\S]*?steps:\n/)?.[0] ?? "",
    /changed_images/,
  );
});

test("a partial build cannot silently widen beyond the validated Bot+Lite path", () => {
  const doc = validMap();
  assert.throws(
    () => candidateBuildPlanFromChangedImages(doc, ["vexaai/vexa-bot"]),
    /unsupported partial candidate build/,
  );
  assert.throws(
    () => candidateBuildPlanFromChangedImages(doc, [
      "vexaai/vexa-bot",
      "vexaai/v012-runtime",
    ]),
    /unsupported partial candidate build/,
  );
});

test("a release with no prior candidate map retains the full current (eleven-image) plan", () => {
  const plan = candidateBuildPlan(null);
  assert.equal(plan.mode, "full");
  assert.equal(plan.changed_images.length, CURRENT_REQUIRED_IMAGES.length);
  assert.equal(plan.build_matrix.length, CURRENT_REQUIRED_IMAGES.length - 1);
  assert.equal(plan.build_bot, true);
  assert.equal(plan.base_candidate_tag, null);
});

test("refuses any runtime-input drift", () => {
  assert.doesNotThrow(() => assertNoRuntimeInputDrift([]));
  assert.throws(
    () => assertNoRuntimeInputDrift(["meetings/runtime/vexa_runtime/app.py"]),
    /new candidate|runtime image inputs differ/,
  );
});

test("v0.12.25 canonical packet binds the rc.1 train candidate", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.25/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "d9d0cdd13623cb1a9b3772adff271b2b1b0aa457c11a7286cfb13655d813b289",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.12.25");
  assert.equal(map.candidate_tag, "v0.12.25-rc.1");
  assert.equal(map.build_source, "dedb017355aa5a2827b6c910b87d91c730b33963");
  assert.equal(
    map.build_run,
    "https://github.com/Vexa-ai/vexa/actions/runs/33303578205",
  );
  assert.equal(
    map.images["vexaai/vexa-bot"].digest,
    "sha256:65f6904b98abb110f591c5082f12319955723e2a6e2c777f26aac9709548f00a",
  );
});

test("v0.12.28 canonical packet binds the v0.12.28-rc.5 candidate (schema 2, eleven images, four build sources)", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.28/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "4f35cf6205a9f01b3acd22a27579dbab48411ad05bb5c80c1b9ec1f919d75431",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.12.28");
  assert.equal(map.schema_version, 2);
  assert.equal(map.candidate_tag, "v0.12.28-rc.5");
  assert.equal(map.build_source, "c1d0ef6f0456cc7907e89e0fa911f069597c7297");
  // The bot is the image production runs (estate entry 48), not a rebuild.
  assert.equal(map.images["vexaai/vexa-bot"].digest, "sha256:e2398bfac7fa8671c209e996bc6451598b58438c851956ec050a0300f5a5354b");
  assert.equal(map.images["vexaai/vexa-bot"].build_source, "2b60c6ce943c43ee77a0acaa36bcf5f73ef9e79a");
  // Seven images carry the v0.12.27 bytes unchanged.
  const v27 = JSON.parse(readFileSync(new URL("../../../docs/releases/v0.12.27/candidate-images.json", import.meta.url)));
  for (const image of [
    "vexaai/v012-admin-api", "vexaai/v012-runtime", "vexaai/v012-agent-worker", "vexaai/v012-agent-api",
    "vexaai/v012-gateway", "vexaai/v012-mcp", "vexaai/v012-flows",
  ]) {
    assert.equal(map.images[image].digest, v27.images[image].digest, image);
    assert.equal(map.images[image].build_source, "71321ad0fff535b2b565045d56abe315773710fd", image);
  }
  assert.equal(Object.keys(map.images).length, 11);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    21,
  );
});

test("v0.12.27 canonical packet binds the v0.12.27-rc.5 train candidate (schema 2, eleven images)", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.27/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "5dfc6f51c2b2cde6ba0f152b06de0ae35624c09e8ad159b3555cd92c6674178d",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.12.27");
  assert.equal(map.schema_version, 2);
  assert.equal(map.candidate_tag, "v0.12.27-rc.5");
  assert.equal(map.build_source, "71321ad0fff535b2b565045d56abe315773710fd");
  assert.equal(map.images["vexaai/vexa-bot"].digest, "sha256:423c487aadb81514c71c9786758a3a730acbf5495e9593930da50c7442f158c1");
  assert.equal(Object.keys(map.images).length, 11);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    21,
  );
});

test("v0.12.26 canonical packet binds the rc.1 train candidate", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.12.26/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "91e5d99e0b1c801902a2da3b7f4f5b4f78a23339a30ca87311cee81f4639477f",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.12.26");
  assert.equal(map.candidate_tag, "v0.12.26-rc.1");
  assert.equal(map.images["vexaai/vexa-bot"].digest, "sha256:d0d0444e04932a911866b8e9c4e6629a7830339bafb0c76117186479f62cbffa");
});

test("v0.13.0 canonical packet binds the alpha.3 train candidate (schema 2, eleven images)", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.13.0/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "274e2e6a2dfae70fc00fe7c99eb44af29864d7a07bc69ed25b4f73e0f4c8dae8",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.13.0");
  assert.equal(map.schema_version, 2);
  assert.equal(map.candidate_tag, "v0.13.0-alpha.3");
  assert.equal(map.build_source, "a549fef5e9664299e385e585f3b3cbf907888e6f");
  assert.equal(
    map.build_run,
    "https://github.com/Vexa-ai/vexa/actions/runs/34053444728",
  );
  assert.equal(
    map.images["vexaai/vexa-bot"].digest,
    "sha256:d3a80ff329f94b2ac58ce0e92af53fb0324ddddd5539f319ae06aa935c76d337",
  );
  assert.equal(Object.keys(map.images).length, 11);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    21,
  );
});

test("v0.13.1 canonical packet binds the alpha.2 train candidate (schema 2, eleven images)", () => {
  const raw = readFileSync(
    new URL("../../../docs/releases/v0.13.1/candidate-images.json", import.meta.url),
  );
  assert.equal(
    createHash("sha256").update(raw).digest("hex"),
    "b59c9279b37c0be9854122e9b3eb61238641666c0c5fdef49ead36c00443944a",
  );
  const map = validateCandidateMap(JSON.parse(raw), "v0.13.1");
  assert.equal(map.schema_version, 2);
  assert.equal(map.candidate_tag, "v0.13.1-alpha.2");
  assert.equal(map.build_source, "036911efa92dc1e97f597926fbbbe7ea09f337c5");
  assert.equal(
    map.build_run,
    "https://github.com/Vexa-ai/vexa/actions/runs/34096619850",
  );
  assert.equal(
    map.images["vexaai/vexa-bot"].digest,
    "sha256:e9a9876ed7c2ccfd140c61624d7e471a10aabf22647f5a48d3ceb986b12f1ce4",
  );
  assert.equal(Object.keys(map.images).length, 11);
  assert.equal(
    Object.values(map.images).reduce(
      (count, image) => count + Object.keys(image.platform_manifests).length,
      0,
    ),
    21,
  );
});

test("everything a Dockerfile copies from the repository is an input of its image", () => {
  const file = {
    ...Object.fromEntries(["admin-api:identity", "runtime", "meeting-api", "gateway", "mcp:clients/mcp", "dashboard:clients/dashboard"]
      .map((x) => x.split(":")).map(([image, folder]) => [`vexaai/vexa-${image}`, `meetings/${folder ?? image}/Dockerfile`])),
    "vexaai/vexa-bot": "meetings/bot/Dockerfile",
    "vexaai/vexa-lite": "meetings/shared/deploy/lite/Dockerfile.lite",
  };
  for (const [image, dockerfile] of Object.entries(file)) {
    const inputs = RUNTIME_INPUTS_BY_IMAGE[image];
    const copied = readFileSync(dockerfile, "utf8").split("\n").filter((l) => /^COPY\s/.test(l) && !l.includes("--from="))
      .flatMap((l) => l.trim().split(/\s+/).slice(1, -1).filter((w) => !w.startsWith("--")));
    assert.ok(copied.length > 2, dockerfile);
    const missing = copied.filter((p) => !inputs.some((i) => p === i || p.startsWith(`${i}/`)));
    assert.deepEqual(missing, [], `${image} copies what its inputs do not name`);
  }
});
