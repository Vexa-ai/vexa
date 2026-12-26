import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { guardTree } from "../../tests/test-tree.mjs";
import { IMAGES, assertNoPreRelease, preReleaseTags } from "../stable-needs-map.mjs";

guardTree();

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "..");
const answer = (names, status = 200) => ({ status, ok: status < 300, json: async () => ({ results: names.map((name) => ({ name })) }) });
const wait = async () => {};

test("a pre-release of the version on any one image refuses the stable version", async () => {
  const last = IMAGES.at(-1);
  const fetchImpl = async (url) => answer(url.includes(`/${last}/`) ? ["v0.15.0-rc.1"] : []);
  await assert.rejects(assertNoPreRelease("v0.15.0", { fetchImpl, wait }), /v0\.15\.0-rc\.1.*candidate-images\.json is not in this commit/);
});

test("other versions, and a repository that does not exist yet, refuse nothing", async () => {
  let n = 0;
  const fetchImpl = async () => (n++ % 2 ? answer([], 404) : answer(["v0.15.0", "v10.15.0-rc.1", "v0.15.0rc1"]));
  await assertNoPreRelease("v0.15.0", { fetchImpl, wait });
  assert.equal(n, IMAGES.length);
});

test("an answer that cannot be read stops the run after the retries", async () => {
  let n = 0;
  await assert.rejects(preReleaseTags("vexaai/vexa-bot", "v0.15.0", { fetchImpl: async () => (n++, answer([], 429)), wait }), /HTTP 429/);
  assert.equal(n, 4);
  await assert.rejects(preReleaseTags("vexaai/vexa-bot", "v0.15.0", { fetchImpl: async () => { throw new Error("reset"); }, wait }), /reset/);
});

test("only a stable version is asked about", async () => {
  await assert.rejects(assertNoPreRelease("v0.15.0-rc.1", { fetchImpl: async () => answer([]) }), /not a stable version/);
});

test("release-images asks before it plans a build, for a stable version without a map", () => {
  const flow = readFileSync(join(ROOT, ".github/workflows/release-images.yml"), "utf8");
  const step = flow.slice(flow.indexOf("- name: Resolve an exact witnessed candidate"), flow.indexOf("- name: Resolve the fail-closed image build plan"));
  assert.match(step, /if \[ ! -f "\$MAP" \]; then\n\s+if \[ "\$PRERELEASE" != "true" \]; then node shared\/checks\/release\/stable-needs-map\.mjs "\$VERSION"; fi/);
  assert.match(step, /PRERELEASE: \$\{\{ steps\.version\.outputs\.prerelease \}\}/);
});
