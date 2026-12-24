// A version tag that is published is never moved to another image.
// Run: node --test shared/checks/release/tests/version-tag.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { guardTree } from "../../tests/test-tree.mjs";
import { LABELS } from "../image-labels.mjs";
import { parse, versionTag } from "../version-tag.mjs";

guardTree();

const hex = (c) => `sha256:${c.repeat(64)}`;
const version = "v1.0.0-rc.1";
const want = { revision: "a".repeat(40), source: "https://github.com/Vexa-ai/vexa" };

/** A registry that has the tag on the images of `tags`, each { digest, revision }; `status` answers every read of a tag. */
function registry(tags, status) {
  return {
    authBase: "https://auth.invalid", registryBase: "https://registry.invalid", service: "s", username: "u", password: "p",
    fetchImpl: async (url) => {
      const { pathname } = new URL(url);
      if (pathname === "/token") return Response.json({ token: "t" });
      const [, image, kind, reference] = /^\/v2\/(.+)\/(manifests|blobs)\/(.+)$/.exec(pathname);
      const tag = tags[image];
      if (status) return new Response("", { status });
      if (kind === "blobs") {
        const labels = { [LABELS.revision]: tag.revision, [LABELS.source]: want.source, [LABELS.version]: version };
        return Response.json({ os: "linux", architecture: reference === hex("8") ? "amd64" : "arm64", config: { Labels: labels } });
      }
      if (!tag) return new Response("", { status: 404 });
      const child = { [hex("6")]: hex("8"), [hex("7")]: hex("9") }[reference];
      if (child) return Response.json({ config: { digest: child } }, { headers: { "docker-content-digest": reference } });
      const manifests = ["amd64", "arm64"].map((architecture, i) => ({ digest: hex("67"[i]), platform: { os: "linux", architecture } }));
      return Response.json({ manifests }, { headers: { "docker-content-digest": tag.digest } });
    },
  };
}
const ask = (tags, over = {}, status) => versionTag({ images: ["vexaai/one"], version, want, registry: registry(tags, status), ...over });
const mine = { digest: hex("1"), revision: want.revision };

test("a tag no image has may be pushed", async () => assert.equal(await ask({}), "absent"));

test("this commit's own image is kept, another commit's is refused", async () => {
  assert.equal(await ask({ "vexaai/one": mine }), "present");
  await assert.rejects(ask({ "vexaai/one": { ...mine, revision: "b".repeat(40) } }), /would change; take a new version[\s\S]*revision is b{40}/);
});

test("by digest, only the same digest passes", async () => {
  assert.equal(await ask({ "vexaai/one": mine }, { want: { digest: hex("1") } }), "present");
  await assert.rejects(ask({ "vexaai/one": mine }, { want: { digest: hex("2") } }), /is sha256:1{64}, not sha256:2{64}/);
});

test("a tag on some of the names only is refused", async () => {
  await assert.rejects(ask({ "vexaai/one": mine }, { images: ["vexaai/one", "vexaai/two"] }), /on vexaai\/one but not on vexaai\/two/);
});

test("an answer that does not say whether the tag is there is no absence", async () => {
  for (const status of [401, 403, 429, 500]) await assert.rejects(ask({}, {}, status), new RegExp(`HTTP ${status}`));
});

test("a wrong call is refused", () => {
  for (const argv of [[], ["--version", version, "one"], ["--version", version, "--digest", "x", "one"], ["--version", version, "--revision", "abc", "--source", "s", "one"]]) {
    assert.throws(() => parse(argv));
  }
});

const yaml = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "../../../../.github/workflows/release-images.yml"), "utf8");
const code = yaml.split("\n").filter((l) => !/^\s*#/.test(l)).join("\n");
const job = (name) => new RegExp(`\\n  ${name}:\\n([\\s\\S]*?)(?=\\n  [a-z][a-z0-9-]*:\\n|$)`).exec(code)[1];

test("the workflow asks before each way it has of setting a version tag", () => {
  assert.match(job("preflight"), /build_mode == 'full'[\s\S]*version-tag\.mjs/);
  for (const [name, push] of [["build", "uses: docker/build-push-action@"], ["build-bot", "docker push "]]) {
    const steps = job(name).split(/\n      - /);
    const asks = steps.findIndex((s) => s.includes("version-tag.mjs"));
    const pushes = steps.findIndex((s) => s.includes(push));
    assert.ok(asks > 0 && asks < pushes, name);
    assert.match(steps[asks], /\n        id: tag\n/, name);
    assert.match(steps[pushes], /if: steps\.tag\.outputs\.state == 'absent'/, name);
  }
  const alias = job("alias-candidate");
  assert.equal(alias.match(/imagetools create/g).length, alias.match(/version-tag\.mjs/g).length);
  assert.doesNotMatch(alias, /2>\/dev\/null/, "a failed read is not an absent tag");
});

test("the workflow reads no cache that another run could have written", () => {
  assert.doesNotMatch(code, /cache-(from|to)|type=gha|actions\/cache|\bcache: (pnpm|npm|yarn|pip)|enable-cache: true/);
  for (const [action, off] of [["setup-buildx-action", "cache-binary: false"], ["setup-qemu-action", "cache-image: false"]]) {
    const steps = code.split(/\n      - /).filter((s) => s.includes(`docker/${action}@`));
    assert.ok(steps.length > 0 && steps.every((s) => s.includes(off)), `${action} without ${off}`);
  }
});
