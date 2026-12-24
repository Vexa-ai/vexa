#!/usr/bin/env node
/**
 * Every published image names the commit it was made from.
 *
 *   image-labels.mjs --version v0.15.0-rc.1 --revision <commit> --source <repository address> [--out FILE] <image...>
 *   image-labels.mjs --candidate-map FILE --source <repository address>
 *
 * The first form reads each image's tag once, then everything else by digest: the image of every platform must
 * carry the three labels below with these values. FILE gets the digests read, in the shape of the `images` of a
 * candidate map (shared/docs/releases/README.md), so that the map is copied from what was checked. The second form
 * reads the digests a candidate map names, each against that image's own build commit and candidate tag.
 * An image that is given its commit as a build argument (`revision_arg` in candidate-image-map.mjs) must name the same
 * commit in its environment. With --single linux/amd64 the reference must be that platform's image itself: an index is
 * refused, also one that holds nothing beside the image but an attestation.
 *
 * Docker Hub credentials come from DOCKERHUB_USERNAME and DOCKERHUB_TOKEN. Nothing is written to the registry.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { BUILD_MATRIX_BY_IMAGE } from "./candidate-image-map.mjs";
import { bearerToken, isAttestation, platformKey, registryBlob, registryManifest, RegistryValidationError } from "./registry-candidate-validate.mjs";

export const LABELS = {
  revision: "org.opencontainers.image.revision",
  source: "org.opencontainers.image.source",
  version: "org.opencontainers.image.version",
};
const AMD64_ONLY = new Set(["vexaai/vexa-bot"]);
const platformsOf = (image) => (AMD64_ONLY.has(image) ? ["linux/amd64"] : ["linux/amd64", "linux/arm64"]);

/** What is wrong with one image's labels, as lines; empty when nothing is. */
export function labelFaults(name, labels, want) {
  return Object.entries(LABELS)
    .filter(([key, label]) => (labels ?? {})[label] !== want[key])
    .map(([key, label]) => `${name}: ${label} is ${(labels ?? {})[label] ?? "not set"}, expected ${want[key]}`);
}

/** The same for the commit the image keeps in its environment, when it was given one. */
export function revisionFaults(name, image, env, revision) {
  const arg = BUILD_MATRIX_BY_IMAGE[image]?.revision_arg;
  const found = arg && (env ?? []).filter((e) => e.startsWith(`${arg}=`)).at(-1)?.slice(arg.length + 1);
  return !arg || found === revision ? [] : [`${name}: ${arg} is ${found ?? "not set"}, expected ${revision}`];
}

/** Read one image: { row, faults }. `reference` is a tag or a digest. */
export async function readImage({ image, reference, want, registry }) {
  const repository = image.replace(/^docker\.io\//, "");
  const token = await bearerToken({ ...registry, repository });
  const read = (ref) => registryManifest({ ...registry, repository, reference: ref, token });
  const top = await read(reference);
  if (!/^sha256:[0-9a-f]{64}$/.test(top.digest ?? "")) {
    throw new RegistryValidationError("identity", `${image}:${reference}: the registry gave no digest`);
  }
  const index = Array.isArray(top.body.manifests) ? top.body.manifests : null;
  const row = { digest: top.digest, platforms: want.single ? [want.single] : platformsOf(image), attestations: Boolean(index?.some(isAttestation)), platform_manifests: {} };
  if (want.single && index) return { row, faults: [`${image}@${top.digest}: is an index, expected one ${want.single} image`] };
  const faults = [];
  for (const platform of row.platforms) {
    const digest = index ? index.find((m) => !isAttestation(m) && platformKey(m.platform) === platform)?.digest : top.digest;
    if (!digest) { faults.push(`${image}@${top.digest}: no ${platform} image`); continue; }
    const manifest = index ? (await read(digest)).body : top.body;
    const config = await registryBlob({ ...registry, repository, digest: manifest.config?.digest, token });
    if (platformKey(config) !== platform) { faults.push(`${image}@${digest}: is ${platformKey(config)}, expected ${platform}`); continue; }
    row.platform_manifests[platform] = { manifest_digest: digest, config_digest: manifest.config.digest };
    const name = `${image}@${digest} (${platform})`;
    faults.push(...labelFaults(name, config.config?.Labels, want), ...revisionFaults(name, image, config.config?.Env, want.revision));
  }
  return { row, faults };
}

/** [{ image, reference, want }] for a candidate map: each image by digest, against the build it came from. */
export function fromCandidateMap(map, source) {
  return Object.entries(map.images).map(([image, row]) => ({
    image,
    reference: row.digest,
    want: { revision: row.build_source ?? map.build_source, version: row.candidate_tag ?? map.candidate_tag, source },
  }));
}

/** A rate limit or a network fault is waited out; a wrong answer is not asked for again. */
export async function patiently(read, waits = [15, 30, 60, 120], sleep = (s) => new Promise((r) => setTimeout(r, s * 1000))) {
  for (const wait of [...waits, null]) {
    try {
      return await read();
    } catch (error) {
      if (wait === null || !["quota", "network"].includes(error.kind)) throw error;
      console.error(`· ${error.message}; again in ${wait} s`);
      await sleep(wait);
    }
  }
}

function parse(argv) {
  const options = {};
  const images = [];
  for (let i = 0; i < argv.length; i += 1) {
    const flag = /^--(version|revision|source|single|out|candidate-map)$/.exec(argv[i]);
    if (flag) options[flag[1]] = argv[(i += 1)];
    else if (argv[i].startsWith("--")) throw new Error(`unknown option ${argv[i]}`);
    else images.push(argv[i]);
  }
  if (!options.source) throw new Error("--source is required");
  if (options["candidate-map"]) return { plan: fromCandidateMap(JSON.parse(readFileSync(options["candidate-map"], "utf8")), options.source), out: options.out };
  if (!options.version || !/^[0-9a-f]{40}$/.test(options.revision ?? "")) throw new Error("--version and --revision, a full commit id, are required");
  if (!images.length) throw new Error("no image named");
  const want = { revision: options.revision, version: options.version, source: options.source, single: options.single };
  return { plan: images.map((image) => ({ image, reference: options.version, want })), out: options.out };
}

async function main() {
  const { plan, out } = parse(process.argv.slice(2));
  const { DOCKERHUB_USERNAME: username, DOCKERHUB_TOKEN: password } = process.env;
  if (!username || !password) throw new Error("DOCKERHUB_USERNAME and DOCKERHUB_TOKEN are required");
  const registry = {
    fetchImpl: fetch, authBase: "https://auth.docker.io", registryBase: "https://registry-1.docker.io", service: "registry.docker.io", username, password,
  };
  const rows = {};
  const faults = [];
  for (const { image, reference, want } of plan) {
    const read = await patiently(() => readImage({ image, reference, want, registry }));
    rows[image] = read.row;
    faults.push(...read.faults);
    if (!read.faults.length) console.log(`✓ ${image}@${read.row.digest}  ${want.revision}`);
  }
  if (faults.length) throw new Error(`images that do not name their build:\n  ${faults.join("\n  ")}`);
  if (out) writeFileSync(out, `${JSON.stringify(rows, null, 2)}\n`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(`::error title=image-labels::${error.message.replaceAll("\n", "%0A")}`);
    process.exit(1);
  });
}
