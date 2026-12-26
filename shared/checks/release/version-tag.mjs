#!/usr/bin/env node
/**
 * A published version tag never changes.
 *
 *   version-tag.mjs --version v0.15.0-rc.1 --revision <commit> --source <repository address> <image...>
 *   version-tag.mjs --version v0.15.0 --digest sha256:<digest> <image>
 *
 * --single linux/amd64 beside --revision: the tag holds that platform's image itself, as image-labels.mjs reads it.
 *
 * Prints `absent` when none of the images has the tag: it may be pushed. Prints `present` when every one of them has it
 * and it is already what this run would publish: by the first form an image whose labels name this version, commit and
 * repository on every platform, by the second form this digest. It is then left as it is, so a run that stopped can be
 * finished. Anything else ends with an error: another image under the tag, the tag on some of the images only, or an
 * answer of the registry that does not say which (a repository that does not exist yet answers 401 on Docker Hub).
 *
 * Docker Hub credentials come from DOCKERHUB_USERNAME and DOCKERHUB_TOKEN. Nothing is written to the registry.
 */
import { pathToFileURL } from "node:url";
import { patiently, readImage } from "./image-labels.mjs";
import { bearerToken, registryManifest } from "./registry-candidate-validate.mjs";

/** The digest a tag names, or null when the repository has no such tag. */
export async function tagDigest({ image, version, registry }) {
  const token = await bearerToken({ ...registry, repository: image });
  try {
    const { digest } = await registryManifest({ ...registry, repository: image, reference: version, token });
    if (!/^sha256:[0-9a-f]{64}$/.test(digest ?? "")) throw new Error(`${image}:${version}: the registry gave no digest`);
    return digest;
  } catch (error) {
    if (error.details?.status === 404) return null;
    throw error;
  }
}

/** "absent" or "present"; throws when a push would change a tag. `want` is { digest } or { revision, source }. */
export async function versionTag({ images, version, want, registry }) {
  const found = [];
  const faults = [];
  for (const image of images) {
    const digest = await tagDigest({ image, version, registry });
    if (!digest) continue;
    found.push(image);
    if (want.digest) {
      if (digest !== want.digest) faults.push(`${image}:${version} is ${digest}, not ${want.digest}`);
    } else {
      faults.push(...(await readImage({ image, reference: digest, want: { ...want, version }, registry })).faults);
    }
  }
  if (!faults.length && found.length && found.length < images.length) {
    faults.push(`${version} is on ${found.join(", ")} but not on ${images.filter((i) => !found.includes(i)).join(", ")}`);
  }
  if (faults.length) throw new Error(`${version} is already published and would change; take a new version:\n  ${faults.join("\n  ")}`);
  return found.length ? "present" : "absent";
}

export function parse(argv) {
  const options = {};
  const images = [];
  for (let i = 0; i < argv.length; i += 1) {
    const flag = /^--(version|revision|source|digest|single)$/.exec(argv[i]);
    if (flag) options[flag[1]] = argv[(i += 1)];
    else if (argv[i].startsWith("--")) throw new Error(`unknown option ${argv[i]}`);
    else images.push(argv[i]);
  }
  const { version, revision, source, digest, single } = options;
  if (!version || !images.length) throw new Error("--version and an image are required");
  if (digest !== undefined) {
    if (!/^sha256:[0-9a-f]{64}$/.test(digest)) throw new Error("--digest is not a sha256 digest");
    return { images, version, want: { digest } };
  }
  if (!/^[0-9a-f]{40}$/.test(revision ?? "") || !source) throw new Error("--revision, a full commit id, and --source, or --digest, are required");
  return { images, version, want: { revision, source, ...(single ? { single } : {}) } };
}

async function main() {
  const asked = parse(process.argv.slice(2));
  const { DOCKERHUB_USERNAME: username, DOCKERHUB_TOKEN: password } = process.env;
  if (!username || !password) throw new Error("DOCKERHUB_USERNAME and DOCKERHUB_TOKEN are required");
  const registry = {
    fetchImpl: fetch, authBase: "https://auth.docker.io", registryBase: "https://registry-1.docker.io", service: "registry.docker.io", username, password,
  };
  console.log(await patiently(() => versionTag({ ...asked, registry })));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(`::error title=version-tag::${error.message.replaceAll("\n", "%0A")}`);
    process.exit(1);
  });
}
