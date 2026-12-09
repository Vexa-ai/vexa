// join-bundle: the real build evaluates with the bot's surface, signatures bind exactly one hash, the
// rollout document edits as the CLI promises, and the S3 signer matches AWS's published example.
// Run: node --test scripts/join-bundle.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  applyRule, buildBundle, bundleIdOf, emptyRollout, evaluateBundle, parseRule, pointerOf, publicPemOf,
  removeRule, rollbackAll, s3Client, sha256Hex, sigv4Headers, signDigest, verifyDigest,
} from "./join-bundle/lib.mjs";

const PKG_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

// The exports the bot's join driver calls (core/meetings/services/bot/src/join-module.ts REQUIRED_EXPORTS).
const BOT_SURFACE = [
  "joinMeeting", "AdmissionError", "leaveGoogleMeet", "leaveMicrosoftTeams", "leaveZoomMeeting", "leaveJitsiMeeting",
  "startGoogleRemovalMonitor", "startTeamsRemovalMonitor", "startZoomRemovalMonitor", "startJitsiRemovalMonitor",
  "stopZoomIncomingVideo",
];

test("the build is one deterministic CommonJS file with the bot's surface", async () => {
  const a = await buildBundle({ pkgRoot: PKG_ROOT });
  const b = await buildBundle({ pkgRoot: PKG_ROOT });
  assert.equal(sha256Hex(a), sha256Hex(b), "same tree, same bytes, same id");
  const mod = evaluateBundle(a.toString("utf8"), { requireFrom: path.join(PKG_ROOT, "package.json") });
  assert.equal(typeof mod.JOIN_API_VERSION, "number");
  for (const name of BOT_SURFACE) assert.equal(typeof mod[name], "function", name);
  assert.doesNotMatch(a.toString("utf8"), /require\("playwright/, "playwright stays the image's, never bundled or required at load");
});

test("a signature binds one hash under one key", () => {
  const { privateKey } = generateKeyPairSync("ed25519");
  const pem = privateKey.export({ type: "pkcs8", format: "pem" }).toString();
  const other = generateKeyPairSync("ed25519").privateKey.export({ type: "pkcs8", format: "pem" }).toString();
  const sha = sha256Hex(Buffer.from("bundle"));
  const sig = signDigest(sha, pem);
  const keys = [{ id: "ours", pem: publicPemOf(pem) }];
  assert.equal(verifyDigest(sha, sig, keys), "ours");
  assert.equal(verifyDigest(sha256Hex(Buffer.from("other")), sig, keys), null, "another hash");
  assert.equal(verifyDigest(sha, signDigest(sha, other), keys), null, "another key");
  assert.throws(() => signDigest(sha, generateKeyPairSync("ec", { namedCurve: "P-256" }).privateKey.export({ type: "pkcs8", format: "pem" })), /not ed25519/);
});

test("ids are the first 16 hex of the sha256", () => {
  assert.equal(bundleIdOf("a".repeat(64)), "a".repeat(16));
  assert.throws(() => bundleIdOf("xyz"));
});

test("rules parse as the CLI documents them", () => {
  assert.deepEqual(parseRule("default"), { kind: "default" });
  assert.deepEqual(parseRule("percent=10"), { kind: "rule", rule: { name: "percent", percent: 10 } });
  assert.deepEqual(parseRule("rooms=abc-defg-hij,xyz", { name: "test-rooms", platforms: "google_meet" }),
    { kind: "rule", rule: { name: "test-rooms", match: { rooms: ["abc-defg-hij", "xyz"] }, platforms: ["google_meet"] } });
  assert.deepEqual(parseRule("users=1,22", { by: "user" }), { kind: "rule", rule: { name: "users", match: { users: [1, 22] }, by: "user" } });
  assert.throws(() => parseRule("percent=101"));
  assert.throws(() => parseRule("users=bob"));
  assert.throws(() => parseRule("emails=a@b"));
  assert.throws(() => parseRule("rooms="));
  assert.throws(() => parseRule("percent=5", { by: "company" }));
});

test("the rollout document: rules replace by name, rollback clears, revisions count up", () => {
  const p1 = pointerOf({ id: "1".repeat(16), sha256: "1".repeat(64), sig: "s1" }, "join-bundles/");
  const p2 = pointerOf({ id: "2".repeat(16), sha256: "2".repeat(64), sig: "s2" }, "join-bundles/");
  assert.equal(p1.key, `join-bundles/${"1".repeat(64)}.js`);
  let doc = applyRule(emptyRollout(), parseRule("rooms=abc", { name: "test-rooms" }), p1);
  doc = applyRule(doc, parseRule("percent=10", { name: "ab" }), p2);
  doc = applyRule(doc, parseRule("rooms=abc,def", { name: "test-rooms" }), p2);
  assert.equal(doc.revision, 3);
  assert.deepEqual(doc.rules.map((r) => [r.name, r.bundle.id]), [["test-rooms", "2".repeat(16)], ["ab", "2".repeat(16)]]);
  doc = applyRule(doc, parseRule("default"), p1);
  assert.equal(doc.default.id, "1".repeat(16));
  doc = applyRule(doc, parseRule("default"), null);
  assert.equal(doc.default, null, "rollout baked default = the pointer back on the image's join");
  doc = removeRule(doc, "ab");
  assert.deepEqual(doc.rules.map((r) => r.name), ["test-rooms"]);
  assert.throws(() => removeRule(doc, "nope"));
  doc = rollbackAll(doc, { updated_by: "t" });
  assert.deepEqual([doc.default, doc.rules, doc.revision, doc.updated_by], [null, [], 7, "t"]);
});

test("SigV4 matches AWS's published GET-object example", () => {
  // docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html, "GET Object".
  const h = sigv4Headers({
    method: "GET", url: "https://examplebucket.s3.amazonaws.com/test.txt", region: "us-east-1",
    accessKey: "AKIAIOSFODNN7EXAMPLE", secretKey: "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    now: new Date("2013-05-24T00:00:00Z"), extra: { range: "bytes=0-9" },
  });
  assert.equal(h.authorization,
    "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, " +
    "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, " +
    "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41");
});

test("the S3 client: path-style keys, 404 is absence, errors name the key", async () => {
  const calls = [];
  const s3 = s3Client({
    endpoint: "https://objects.example.com/", bucket: "b", accessKey: "k", secretKey: "s",
    fetchImpl: async (url, init) => {
      calls.push([init.method, url]);
      if (url.endsWith("missing.json")) return { ok: false, status: 404, text: async () => "" };
      if (url.endsWith("denied.json")) return { ok: false, status: 403, text: async () => "AccessDenied" };
      return { ok: true, status: 200, arrayBuffer: async () => new TextEncoder().encode("{}").buffer };
    },
  });
  await s3.put("join-bundles/a b.js", Buffer.from("x"), "application/javascript");
  assert.deepEqual(calls[0], ["PUT", "https://objects.example.com/b/join-bundles/a%20b.js"]);
  assert.equal(await s3.get("join-bundles/missing.json"), null);
  await assert.rejects(s3.get("join-bundles/denied.json"), /denied\.json: HTTP 403 AccessDenied/);
  assert.throws(() => s3Client({ endpoint: "x", bucket: "b" }), /JOIN_BUNDLE_S3_ACCESS_KEY/);
});
