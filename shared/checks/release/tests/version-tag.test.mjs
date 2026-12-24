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
const version = "v0.15.0-rc.1";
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

const workflows = join(dirname(fileURLToPath(import.meta.url)), "../../../../.github/workflows");
// The text of a workflow without its comments.
const workflow = (name) => readFileSync(join(workflows, name), "utf8").split("\n").filter((l) => !/^\s*#/.test(l)).join("\n");
const code = workflow("release-images.yml");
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

// Every action the release runs use, at its major version, with the input that turns off a cache it
// has on by default, or null when its input list has no such cache. A new action or a new major
// version is read first and then added here.
const ACTIONS = {
  "actions/attest-build-provenance v2": null,
  "actions/checkout v4": null,
  "actions/download-artifact v4": null,
  "actions/setup-node v4": null,
  "actions/upload-artifact v4": null,
  "aquasecurity/trivy-action v0": "cache: false",
  "astral-sh/setup-uv v5": "enable-cache: false",
  "docker/build-push-action v6": null,
  "docker/login-action v3": null,
  "docker/setup-buildx-action v3": "cache-binary: false",
  "docker/setup-qemu-action v3": "cache-image: false",
  "jlumbroso/free-disk-space v1": null,
  "pnpm/action-setup v4": null,
};

test("the release runs read no cache that another run could have written", () => {
  for (const file of ["images", "candidate", "publish", "verify"]) {
    const text = workflow(`release-${file}.yml`);
    assert.doesNotMatch(text, /cache-(from|to)|type=gha|actions\/cache|\bcache: (?!false)|enable-cache: (?!false)/, file);
    for (const step of text.split(/\n      - /).slice(1)) {
      const used = step.match(/uses: ([^.\s@][^\s@]*)@[0-9a-f]{40} # (v\d+)/);
      if (!used) {
        assert.doesNotMatch(step, /^(\s*)uses: [^.]/m, `${file}: an action without a commit and a version`);
        continue;
      }
      const name = `${used[1]} ${used[2]}`;
      assert.ok(name in ACTIONS, `${file}: ${name} is not in the list`);
      const off = ACTIONS[name];
      assert.ok(!off || new RegExp(`[\\s{]${off}\\b`).test(step), `${file}: ${name} without ${off}`);
    }
  }
});
