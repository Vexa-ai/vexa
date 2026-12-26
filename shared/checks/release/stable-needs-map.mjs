#!/usr/bin/env node
// Refuses a stable version that has no candidate map while a pre-release of it is on Docker Hub. The stable tags must name the
// bytes that were tried: with the map, release-images gives them the stable tag; without it, it would make new images and push
// them under the stable tag before release-candidate.yml refused them.
//
// Usage: node shared/checks/release/stable-needs-map.mjs vX.Y.Z
import { pathToFileURL } from "node:url";

import { SERVICES, UNPREFIXED_IMAGES, imageFor } from "./image-names.mjs";

export const HUB = "https://hub.docker.com";
export const IMAGES = [...SERVICES.map(imageFor), ...UNPREFIXED_IMAGES];

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

/** The pre-release tags of `version` that Docker Hub lists for `image`. An answer that cannot be read is an error, not "none". */
export async function preReleaseTags(image, version, { fetchImpl = fetch, wait = sleep, attempts = 4 } = {}) {
  const url = `${HUB}/v2/repositories/${image}/tags?page_size=100&name=${encodeURIComponent(`${version}-`)}`;
  let status = "no answer";
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      const response = await fetchImpl(url);
      status = `HTTP ${response.status}`;
      if (response.status === 404) return [];
      if (response.ok) {
        const names = (await response.json()).results.map((row) => row.name);
        return names.filter((name) => name.startsWith(`${version}-`)).sort();
      }
      if (response.status !== 429 && response.status < 500) break;
    } catch (error) {
      status = error.message;
    }
    if (attempt < attempts) await wait(15_000 * attempt);
  }
  throw new Error(`cannot read the tags of ${image} on Docker Hub (${status})`);
}

/** Throws when any image of the release has a pre-release tag of `version`. */
export async function assertNoPreRelease(version, options = {}) {
  if (!/^v\d+\.\d+\.\d+$/.test(version)) throw new Error(`'${version}' is not a stable version (want vX.Y.Z)`);
  for (const image of IMAGES) {
    const tags = await preReleaseTags(image, version, options);
    if (tags.length > 0)
      throw new Error(
        `${image} is on Docker Hub as ${tags.join(", ")}, and shared/docs/releases/${version}/candidate-images.json is not in this commit. ` +
          `Commit the candidate map of the pre-release that was tried (shared/docs/releases/README.md, step 1a), then run ${version} again. Nothing was pushed.`,
      );
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await assertNoPreRelease(process.argv[2] ?? "");
    console.log(`✓ no pre-release of ${process.argv[2]} is on Docker Hub`);
  } catch (error) {
    console.error(`::error title=Candidate map missing::${error.message}`);
    process.exit(1);
  }
}
