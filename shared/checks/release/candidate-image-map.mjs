#!/usr/bin/env node

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

import {
  FROZEN_SERVICES,
  SERVICE_IMAGES,
  SERVICES,
  UNPREFIXED_IMAGES,
  imageFor,
  legacyImageFor,
  legacyRepositoryFor,
  repositoryFor,
  serviceOf,
} from "./image-names.mjs";

// Image names come from ONE place: shared/checks/release/image-names.mjs. Schema 1-3 packets were frozen under
// the `vexaai/v012-<service>` names and keep validating against them; schema 4 (v0.13.3+) names the
// same images `vexaai/vexa-<service>`.
const L = legacyImageFor;

export const REQUIRED_IMAGES = [
  L("admin-api"),
  L("runtime"),
  L("agent-worker"),
  L("agent-api"),
  L("meeting-api"),
  L("gateway"),
  L("mcp"),
  L("terminal"),
  "vexaai/vexa-bot",
  "vexaai/vexa-lite",
];

// schema_version 2 (v0.12.27+): the flows domain ships as its own image — one image, three
// entrypoints (worker · mailbox · api). Frozen schema-1 packets keep validating against the ten; a v0.12.27+ map must name
// eleven. It is oss_only.
export const FLOWS_IMAGE = L("flows");
export const REQUIRED_IMAGES_V2 = [...REQUIRED_IMAGES, FLOWS_IMAGE];

// schema_version 3 (v0.13.2+): Connections ships the credential broker as its own image
// (ADR-0040). Frozen schema-1 and schema-2 packets keep validating against ten and eleven; a
// v0.13.2+ map must name twelve. Hosted production does not deploy it yet, so it is oss_only.
export const CREDENTIAL_BROKER_IMAGE = L("credential-broker");
export const REQUIRED_IMAGES_V3 = [...REQUIRED_IMAGES_V2, CREDENTIAL_BROKER_IMAGE];

// schema_version 4 (v0.13.3+): the same twelve images under their `vexaai/vexa-<service>` names.
// v0.13.3 also pushes each under its v012- name with the same digest (image-names.mjs).
const RENAME = new Map(FROZEN_SERVICES.map((s) => [legacyImageFor(s), imageFor(s)]));
export const REQUIRED_IMAGES_V4 = REQUIRED_IMAGES_V3.map((i) => RENAME.get(i) || i);

// schema_version 5 (v0.15.0+): the services this tree makes, the bot and Lite.
export const REQUIRED_IMAGES_V5 = [...SERVICE_IMAGES, "vexaai/vexa-bot", "vexaai/vexa-lite"];

// schema_version 6 (v1.0.0+): the Brain's core image joins them. Exactly the images this tree makes, as image-names.mjs
// lists them.
export const REQUIRED_IMAGES_V6 = [...SERVICE_IMAGES, ...UNPREFIXED_IMAGES];
export const CURRENT_SCHEMA_VERSION = 6;
export const CURRENT_REQUIRED_IMAGES = REQUIRED_IMAGES_V6;

export function requiredImagesFor(doc) {
  if (!doc) return CURRENT_REQUIRED_IMAGES;
  if (doc.schema_version === 6) return REQUIRED_IMAGES_V6;
  if (doc.schema_version === 5) return REQUIRED_IMAGES_V5;
  if (doc.schema_version === 4) return REQUIRED_IMAGES_V4;
  if (doc.schema_version === 3) return REQUIRED_IMAGES_V3;
  return doc.schema_version === 2 ? REQUIRED_IMAGES_V2 : REQUIRED_IMAGES;
}

const PROD_DEPLOYED_SERVICES = ["admin-api", "runtime", "meeting-api", "gateway"];
export const PROD_DEPLOYED_IMAGES = new Set([
  ...PROD_DEPLOYED_SERVICES.flatMap((s) => [legacyImageFor(s), imageFor(s)]),
  "vexaai/vexa-bot",
]);

// Every path that can enter each release image. Root-context builds include the
// root .dockerignore because changing it changes which bytes Docker receives.
// Narrow contexts name their whole context. Lite uses Dockerfile.lite.dockerignore
// instead of the root ignore file.
const RUNTIME_INPUTS_BY_SERVICE = {
  "admin-api": [
    ".dockerignore",
    "meetings/identity",
    "meetings/shared/library",
  ],
  "runtime": [
    ".dockerignore",
    "meetings/runtime",
    "meetings/shared/library",
  ],
  "meeting-api": [
    ".dockerignore",
    "meetings/meeting-api",
    "meetings/shared/library",
    "meetings/shared/contracts/invocation.v1/invocation.schema.json",
    "meetings/bot/modules/join/src/join-policy.bounds.json",
    "meetings/bot/hot/settings.bounds.json",
    "meetings/shared/contracts/bot-hot.v1/bot-hot.schema.json",
    "meetings/shared/contracts/lifecycle.v1/lifecycle.schema.json",
    "meetings/shared/contracts/webhook.v1/webhook.schema.json",
    "meetings/shared/contracts/runtime.v1/runtime.schema.json",
    "meetings/shared/contracts/transcription-language.v1/catalog.json",
  ],
  "gateway": [
    ".dockerignore",
    "meetings/gateway",
    "meetings/shared/library",
    "meetings/meeting-api/routes.v1.json",
    "meetings/clients/mcp/vexa_mcp/routes.v1.json",
    "meetings/identity/routes.v1.json",
  ],
  "mcp": [
    "meetings/clients/mcp",
    "meetings/shared/library",
  ],
  // The images of frozen packets this tree no longer makes: their inputs are the folders they came from.
  "terminal": [
    "clients/terminal",
  ],
  "agent-worker": [
    ".dockerignore",
    "core/agent",
    "meetings/shared/contracts/transcript.v1/transcript.schema.json",
  ],
  "agent-api": [
    ".dockerignore",
    "core/agent",
    "meetings/shared/contracts/transcript.v1/transcript.schema.json",
  ],
  "dashboard": [
    "meetings/clients/dashboard",
    "meetings/clients/transcript-rendering",
    "meetings/shared/deploy/helm/charts/vexa/Chart.yaml",
  ],
  "flows": [
    ".dockerignore",
    "core/flows",
    "behavior",
  ],
  "credential-broker": [
    "broker",
  ],
};

export const RUNTIME_INPUTS_BY_IMAGE = {
  ...Object.fromEntries([...new Set([...FROZEN_SERVICES, ...SERVICES])].flatMap((s) => [
    [legacyImageFor(s), RUNTIME_INPUTS_BY_SERVICE[s]],
    [imageFor(s), RUNTIME_INPUTS_BY_SERVICE[s]],
  ])),
  "vexaai/vexa-bot": [
    ".dockerignore",
    "core",
    "meetings/bot",
    "meetings/clients/mcp",
    "meetings/desktop",
    "meetings/gateway",
    "meetings/identity",
    "meetings/meeting-api",
    "meetings/runtime",
    "meetings/shared/checks",
    "meetings/shared/contracts",
    "meetings/shared/deploy/aws-cli",
    "meetings/transcription",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "tsconfig.base.json",
    "turbo.json",
    "shared/docs/licenses",
  ],
  "vexaai/vexa-lite": [
    "meetings/shared/deploy/lite",
    "meetings/shared/deploy/aws-cli",
    "core",
    "meetings/bot",
    "meetings/clients/mcp",
    "meetings/desktop",
    "meetings/gateway",
    "meetings/identity",
    "meetings/meeting-api",
    "meetings/runtime",
    "meetings/shared/checks",
    "meetings/shared/contracts",
    "meetings/shared/library",
    "meetings/transcription",
    "shared/checks",
    "meetings/clients/dashboard",
    "meetings/clients/transcript-rendering",
    "meetings/shared/deploy/helm/charts/vexa/Chart.yaml",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "tsconfig.base.json",
    "turbo.json",
    "shared/docs/licenses",
  ],
  "vexaai/vexa-brain": [
    "brain/agent",
    "brain/core",
    "brain/installer",
    "brain/shared",
  ],
};

// A service that takes the shared library into its image is made from the repository root; its
// Dockerfile then copies paths that begin there.
function contextOf(service) {
  const file = new URL(`../../../${service}/Dockerfile`, import.meta.url);
  return existsSync(file) && /^COPY\s+(?:--\S+\s+)*meetings\//m.test(readFileSync(file, "utf8")) ? "." : service;
}

const BUILD_BY_SERVICE = {
  "admin-api": {
    context: contextOf("meetings/identity"),
    dockerfile: "meetings/identity/Dockerfile",
  },
  "runtime": {
    context: contextOf("meetings/runtime"),
    dockerfile: "meetings/runtime/Dockerfile",
  },
  "meeting-api": {
    context: ".",
    dockerfile: "meetings/meeting-api/Dockerfile",
  },
  "gateway": {
    context: ".",
    dockerfile: "meetings/gateway/Dockerfile",
  },
  "mcp": {
    context: ".",
    dockerfile: "meetings/clients/mcp/Dockerfile",
  },
  "dashboard": {
    context: ".",
    dockerfile: "meetings/clients/dashboard/Dockerfile",
    // The /ws and /b rewrites are compiled into the image; compose's gateway address is the published
    // default. The chart gives the browser the gateway's public address instead (dashboard.publicApiUrl).
    build_args: "VEXA_API_URL=http://gateway:8000",
  },
  // Narrow context: the broker's signer is vendored into its own package, so nothing outside its
  // directory enters the image.
  "credential-broker": {
    context: "broker",
    dockerfile: "broker/Dockerfile",
  },
};

// A frozen schema 1-3 packet keeps building under the name it was frozen with. A current-name row
// also carries `legacy_repository` while the dual push lasts: release-images.yml pushes the one
// build under both tags, so both names hold the same digest.
export const BUILD_MATRIX_BY_IMAGE = {
  ...Object.fromEntries(SERVICES.flatMap((s) => [
    [legacyImageFor(s), { name: s, repository: legacyRepositoryFor(s), ...BUILD_BY_SERVICE[s] }],
    [imageFor(s), {
      name: s, repository: repositoryFor(s),
      ...(FROZEN_SERVICES.includes(s) ? { legacy_repository: legacyRepositoryFor(s) } : {}),
      ...BUILD_BY_SERVICE[s],
    }],
  ])),
  "vexaai/vexa-lite": {
    name: "lite",
    repository: "vexa-lite",
    context: ".",
    dockerfile: "meetings/shared/deploy/lite/Dockerfile.lite",
    free_disk: true,
  },
  // `revision_arg` is the build argument that takes the full commit; the image keeps it in its environment under the same
  // name, and image-labels.mjs reads it back.
  "vexaai/vexa-brain": {
    name: "brain",
    repository: "vexa-brain",
    context: "brain",
    dockerfile: "brain/shared/deploy/images/Dockerfile",
    revision_arg: "BRAIN_BUILD",
  },
};

export const RUNTIME_INPUT_PATHS = [
  ...new Set(Object.values(RUNTIME_INPUTS_BY_IMAGE).flat()),
].sort();

const SHA = /^[0-9a-f]{40}$/;
const DIGEST = /^sha256:[0-9a-f]{64}$/;
const VERSION = /^v\d+\.\d+\.\d+$/;

const fail = (message) => {
  throw new Error(message);
};

export function validateCandidateMap(doc, expectedVersion) {
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) fail("map must be an object");
  if (![1, 2, 3, 4, 5, 6].includes(doc.schema_version)) fail("schema_version must be 1, 2, 3, 4, 5 or 6");
  if (!VERSION.test(doc.release)) fail(`invalid stable release: ${doc.release}`);
  if (expectedVersion && doc.release !== expectedVersion) {
    fail(`map release ${doc.release} does not match requested ${expectedVersion}`);
  }
  if (doc.stable_tag !== doc.release) fail("stable_tag must equal release");
  if (typeof doc.candidate_tag !== "string" || !doc.candidate_tag.startsWith(`${doc.release}-`)) {
    fail("candidate_tag must be a suffixed tag for this release");
  }
  if (!SHA.test(doc.build_source)) fail("build_source must be a full 40-hex SHA");
  if (!SHA.test(doc.validation_source)) fail("validation_source must be a full 40-hex SHA");
  for (const field of ["build_run", "validation_run"]) {
    if (!/^https:\/\/github\.com\/Vexa-ai\/vexa\/actions\/runs\/\d+$/.test(doc[field] || "")) {
      fail(`${field} must be an exact Vexa-ai/vexa Actions run URL`);
    }
  }
  if (!doc.images || typeof doc.images !== "object" || Array.isArray(doc.images)) {
    fail("images must be an object keyed by repository");
  }

  const requiredImages = requiredImagesFor(doc);
  const actual = Object.keys(doc.images).sort();
  const required = [...requiredImages].sort();
  if (actual.join("\n") !== required.join("\n")) {
    fail(`image set mismatch\nactual=${actual.join(",")}\nrequired=${required.join(",")}`);
  }

  for (const image of requiredImages) {
    const row = doc.images[image];
    if (!row || typeof row !== "object") fail(`${image}: row missing`);
    const expectedClass = PROD_DEPLOYED_IMAGES.has(image) ? "prod_deployed" : "oss_only";
    if (row.class !== expectedClass) {
      fail(`${image}: class ${row.class} != ${expectedClass}`);
    }
    if (!DIGEST.test(row.digest || "")) fail(`${image}: invalid digest`);
    if (!Array.isArray(row.platforms)) fail(`${image}: platforms must be an array`);
    const platforms = [...new Set(row.platforms)].sort();
    const expected = image === "vexaai/vexa-bot"
      ? ["linux/amd64"]
      : ["linux/amd64", "linux/arm64"];
    if (platforms.join("\n") !== expected.join("\n")) {
      fail(`${image}: platforms ${platforms.join(",")} != ${expected.join(",")}`);
    }
    if (
      !row.platform_manifests ||
      typeof row.platform_manifests !== "object" ||
      Array.isArray(row.platform_manifests)
    ) {
      fail(`${image}: platform_manifests must be an object`);
    }
    const manifestPlatforms = Object.keys(row.platform_manifests).sort();
    if (manifestPlatforms.join("\n") !== expected.join("\n")) {
      fail(
        `${image}: platform_manifests ${manifestPlatforms.join(",")} != ${expected.join(",")}`,
      );
    }
    for (const platform of expected) {
      const identity = row.platform_manifests[platform];
      if (!identity || typeof identity !== "object") {
        fail(`${image}: platform identity missing for ${platform}`);
      }
      if (!DIGEST.test(identity.manifest_digest || "")) {
        fail(`${image}: invalid manifest digest for ${platform}`);
      }
      if (!DIGEST.test(identity.config_digest || "")) {
        fail(`${image}: invalid config digest for ${platform}`);
      }
    }
    if (image !== "vexaai/vexa-bot" && row.attestations !== true) {
      fail(`${image}: multi-platform image must record attestations=true`);
    }
    if (typeof row.evidence !== "string" || row.evidence.trim() === "") {
      fail(`${image}: evidence is required`);
    }
    const overrideFields = [
      "candidate_tag",
      "build_source",
      "validation_source",
      "validation_run",
    ];
    const overrideCount = overrideFields.filter((field) => row[field] !== undefined).length;
    if (overrideCount !== 0 && overrideCount !== overrideFields.length) {
      fail(`${image}: candidate override must define ${overrideFields.join(",")}`);
    }
    if (overrideCount === overrideFields.length) {
      if (
        typeof row.candidate_tag !== "string" ||
        !row.candidate_tag.startsWith(`${doc.release}-`)
      ) {
        fail(`${image}: invalid candidate_tag override`);
      }
      if (!SHA.test(row.build_source)) fail(`${image}: invalid build_source override`);
      if (!SHA.test(row.validation_source)) fail(`${image}: invalid validation_source override`);
      if (
        !/^https:\/\/github\.com\/Vexa-ai\/vexa\/actions\/runs\/\d+$/.test(
          row.validation_run || "",
        )
      ) {
        fail(`${image}: invalid validation_run override`);
      }
    }
  }
  return doc;
}

export function assertNoRuntimeInputDrift(changedPaths) {
  if (changedPaths.length > 0) {
    fail(
      "runtime image inputs differ from the witnessed build source:\n" +
      changedPaths.map((path) => `  ${path}`).join("\n"),
    );
  }
}

export function runtimeInputDrift(buildSource, head = "HEAD", cwd = process.cwd()) {
  return runtimeInputDriftForPaths(buildSource, head, RUNTIME_INPUT_PATHS, cwd);
}

export function runtimeInputDriftForPaths(
  buildSource,
  head,
  inputPaths,
  cwd = process.cwd(),
) {
  const output = execFileSync(
    "git",
    ["diff", "--name-only", `${buildSource}..${head}`, "--", ...inputPaths],
    { cwd, encoding: "utf8" },
  );
  return output.split("\n").map((line) => line.trim()).filter(Boolean);
}

export function candidateInputDrift(doc, head = "HEAD", cwd = process.cwd()) {
  return requiredImagesFor(doc).flatMap((image) => {
    const row = doc.images[image];
    const buildSource = row.build_source || doc.build_source;
    return runtimeInputDriftForPaths(
      buildSource,
      head,
      RUNTIME_INPUTS_BY_IMAGE[image],
      cwd,
    ).map((path) => `${image}: ${path}`);
  });
}

export function candidateChangedImages(doc, head = "HEAD", cwd = process.cwd()) {
  return requiredImagesFor(doc).filter((image) => {
    const row = doc.images[image];
    const buildSource = row.build_source || doc.build_source;
    return runtimeInputDriftForPaths(
      buildSource,
      head,
      RUNTIME_INPUTS_BY_IMAGE[image],
      cwd,
    ).length > 0;
  });
}

export function candidateBuildPlanFromChangedImages(doc, changedImages) {
  const requiredImages = requiredImagesFor(doc);
  const changed = [...new Set(changedImages)];
  const unknown = changed.filter((image) => !requiredImages.includes(image));
  if (unknown.length > 0) fail(`build plan contains unknown image(s): ${unknown.join(", ")}`);

  const botLite = ["vexaai/vexa-bot", "vexaai/vexa-lite"];
  const exactBotLite =
    changed.length === botLite.length &&
    botLite.every((image) => changed.includes(image));
  const exactFull =
    changed.length === requiredImages.length &&
    requiredImages.every((image) => changed.includes(image));

  if (!exactBotLite && !exactFull) {
    fail(
      "unsupported partial candidate build; only the independently validated " +
      `Bot+Lite delta is allowed (changed: ${changed.join(", ") || "none"})`,
    );
  }

  const selected = exactFull ? requiredImages : botLite;
  const gone = selected.filter((image) => image !== "vexaai/vexa-bot" && !BUILD_MATRIX_BY_IMAGE[image]);
  if (gone.length > 0) fail(`this tree no longer makes ${gone.join(", ")}; plan the full set without a base map`);
  return {
    mode: exactFull ? "full" : "bot-lite-delta",
    changed_images: selected,
    build_matrix: selected
      .filter((image) => image !== "vexaai/vexa-bot")
      .map((image) => ({ ...BUILD_MATRIX_BY_IMAGE[image] })),
    build_bot: selected.includes("vexaai/vexa-bot"),
    base_candidate_tag: doc?.candidate_tag || null,
    // The base candidate's service images under the names it was frozen with (schema 1-3:
    // vexaai/v012-<service>; schema 4: vexaai/vexa-<service>). A delta leg pulls these, not
    // today's names, and retags them to today's names for compose.
    base_service_images: doc ? requiredImagesFor(doc).filter((image) => serviceOf(image)) : [],
  };
}

export function candidateBuildPlan(doc, head = "HEAD", cwd = process.cwd()) {
  if (!doc) {
    return candidateBuildPlanFromChangedImages(
      null,
      CURRENT_REQUIRED_IMAGES,
    );
  }
  return candidateBuildPlanFromChangedImages(
    doc,
    candidateChangedImages(doc, head, cwd),
  );
}

function loadMap(path) {
  return JSON.parse(readFileSync(path, "utf8"));
}

function usage() {
  console.error(
    "usage: candidate-image-map.mjs " +
    "<check|emit-tsv|emit-platform-tsv|check-source-inputs|emit-build-plan> " +
    "<map.json> [expected-version|head]\n" +
    "       candidate-image-map.mjs emit-build-row <image>",
  );
  process.exit(2);
}

function main(argv) {
  const [command, path, arg] = argv;
  if (!command || !path) usage();
  if (command === "emit-build-row") {
    if (!BUILD_MATRIX_BY_IMAGE[path]) fail(`no build row for ${path}`);
    console.log(JSON.stringify(BUILD_MATRIX_BY_IMAGE[path]));
    return;
  }
  const doc = path === "-"
    ? null
    : validateCandidateMap(loadMap(path), command === "check" ? arg : undefined);

  if (command === "check") {
    if (!doc) usage();
    console.log(`✓ ${doc.release}: exact ${requiredImagesFor(doc).length}-image candidate map (schema ${doc.schema_version}) is well formed`);
    return;
  }
  if (command === "emit-tsv") {
    if (!doc) usage();
    for (const image of requiredImagesFor(doc)) {
      const row = doc.images[image];
      console.log(`${image}\t${row.digest}\t${row.candidate_tag || doc.candidate_tag}`);
    }
    return;
  }
  if (command === "emit-platform-tsv") {
    if (!doc) usage();
    for (const image of requiredImagesFor(doc)) {
      const row = doc.images[image];
      for (const platform of row.platforms) {
        const identity = row.platform_manifests[platform];
        console.log(
          [
            image,
            row.digest,
            platform,
            identity.manifest_digest,
            identity.config_digest,
          ].join("\t"),
        );
      }
    }
    return;
  }
  if (command === "check-source-inputs") {
    if (!doc) usage();
    const drift = candidateInputDrift(doc, arg || "HEAD");
    assertNoRuntimeInputDrift(drift);
    console.log(
      `✓ every image input is tree-identical to its witnessed build source → ${arg || "HEAD"}`,
    );
    return;
  }
  if (command === "emit-build-plan") {
    console.log(JSON.stringify(candidateBuildPlan(doc, arg || "HEAD")));
    return;
  }
  usage();
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    console.error(`candidate-image-map: ${error.message}`);
    process.exit(1);
  }
}
