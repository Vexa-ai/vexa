#!/usr/bin/env node
/**
 * join-bundle — ship @vexa/join to running bots without rebuilding the bot image.
 *
 *   join-bundle publish [--skip-tests] [--dry-run --out DIR]   test, build, sign, upload; prints the id
 *   join-bundle rollout <id|baked> <rule> [--name N] [--platform P,…] [--by meeting|user]
 *   join-bundle unroll <rule-name>                              drop one rule
 *   join-bundle rollback                                        every new bot on the baked-in join
 *   join-bundle status                                          print the rollout document
 *   join-bundle build [--out DIR]                               build only (no signature, no upload)
 *   join-bundle keygen --out FILE [--key-id ID]                 a new ed25519 signing key
 *
 * <rule>: default · percent=N · rooms=abc-defg-hij,… · users=12,34 · workspaces=w1,…
 *
 * Environment (the operator's, e.g. through `sops exec-env`; never printed):
 *   JOIN_BUNDLE_S3_ENDPOINT  JOIN_BUNDLE_S3_BUCKET  JOIN_BUNDLE_S3_REGION (default us-east-1)
 *   JOIN_BUNDLE_S3_ACCESS_KEY  JOIN_BUNDLE_S3_SECRET_KEY
 *   JOIN_BUNDLE_PREFIX       object prefix in the bucket (default join-bundles/)
 *   JOIN_BUNDLE_SIGNING_KEY  path to the ed25519 private key (PEM), for publish
 *   JOIN_BUNDLE_TRUST        the bot's trust file (default core/meetings/services/bot/join-bundle-trust.json)
 *
 * README.md (this package) has the whole loop: publish, roll to test rooms, A/B, roll back, read results.
 */
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { generateKeyPairSync } from "node:crypto";
import {
  BUNDLE_SCHEMA, applyRule, buildBundle, bundleIdOf, emptyRollout, evaluateBundle, parseRule, pointerOf,
  publicPemOf, removeRule, rollbackAll, s3Client, sha256Hex, signDigest, verifyDigest,
} from "./join-bundle/lib.mjs";

const PKG_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO_ROOT = path.resolve(PKG_ROOT, "..", "..", "..", "..");
const env = process.env;
const PREFIX = env.JOIN_BUNDLE_PREFIX || "join-bundles/";
const ROLLOUT_KEY = `${PREFIX}rollout.json`;
const TRUST = env.JOIN_BUNDLE_TRUST || path.join(REPO_ROOT, "core/meetings/services/bot/join-bundle-trust.json");

function parseArgs(argv) {
  const pos = [];
  const opt = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const k = a.slice(2);
      const next = argv[i + 1];
      if (next === undefined || next.startsWith("--")) opt[k] = true; else { opt[k] = next; i++; }
    } else pos.push(a);
  }
  return { pos, opt };
}

function die(msg) {
  console.error(`join-bundle: ${msg}`);
  process.exit(1);
}

function trustedKeys() {
  if (!existsSync(TRUST)) die(`no trust file at ${TRUST}`);
  return JSON.parse(readFileSync(TRUST, "utf8")).keys || [];
}

function bucket() {
  return s3Client({
    endpoint: env.JOIN_BUNDLE_S3_ENDPOINT,
    bucket: env.JOIN_BUNDLE_S3_BUCKET,
    region: env.JOIN_BUNDLE_S3_REGION || "us-east-1",
    accessKey: env.JOIN_BUNDLE_S3_ACCESS_KEY,
    secretKey: env.JOIN_BUNDLE_S3_SECRET_KEY,
  });
}

function git(...args) {
  try { return execFileSync("git", args, { cwd: PKG_ROOT, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim(); } catch { return ""; }
}

/** Build, then evaluate the result the way the bot will, before it can be signed. */
async function buildChecked() {
  const bytes = await buildBundle({ pkgRoot: PKG_ROOT });
  const exportsOf = evaluateBundle(bytes.toString("utf8"), { requireFrom: path.join(PKG_ROOT, "package.json") });
  if (typeof exportsOf.JOIN_API_VERSION !== "number") die("the build exports no JOIN_API_VERSION");
  if (typeof exportsOf.joinMeeting !== "function") die("the build exports no joinMeeting");
  const sha256 = sha256Hex(bytes);
  return { bytes, sha256, id: bundleIdOf(sha256), joinApi: exportsOf.JOIN_API_VERSION };
}

async function cmdBuild(opt) {
  const b = await buildChecked();
  const out = path.resolve(opt.out || path.join(PKG_ROOT, "dist-bundle"));
  mkdirSync(out, { recursive: true });
  writeFileSync(path.join(out, `${b.sha256}.js`), b.bytes);
  console.log(JSON.stringify({ id: b.id, sha256: b.sha256, size: b.bytes.length, join_api: b.joinApi, file: path.join(out, `${b.sha256}.js`) }, null, 2));
}

async function cmdPublish(opt) {
  if (!opt["skip-tests"]) {
    console.error("join-bundle: module tests…");
    const t0 = Date.now();
    execFileSync("pnpm", ["run", "test"], { cwd: PKG_ROOT, stdio: ["ignore", "inherit", "inherit"] });
    execFileSync("node", ["scripts/check-isolation.js"], { cwd: PKG_ROOT, stdio: ["ignore", "inherit", "inherit"] });
    console.error(`join-bundle: tests green in ${Math.round((Date.now() - t0) / 1000)}s`);
  }
  const keyPath = env.JOIN_BUNDLE_SIGNING_KEY;
  if (!keyPath) die("JOIN_BUNDLE_SIGNING_KEY (path to the ed25519 private key) is not set");
  const b = await buildChecked();
  const sig = signDigest(b.sha256, readFileSync(keyPath, "utf8"));
  const keyId = verifyDigest(b.sha256, sig, trustedKeys());
  if (!keyId) die(`the signing key is not in ${path.relative(REPO_ROOT, TRUST)}: a bot would refuse this bundle`);
  const manifest = {
    schema: BUNDLE_SCHEMA,
    id: b.id,
    sha256: b.sha256,
    size: b.bytes.length,
    sig,
    key_id: keyId,
    join_api: b.joinApi,
    git: { sha: git("rev-parse", "HEAD"), branch: git("rev-parse", "--abbrev-ref", "HEAD"), dirty: git("status", "--porcelain", "--", ".") !== "" },
    published_at: new Date().toISOString(),
    published_by: os.userInfo().username,
  };
  if (opt["dry-run"]) {
    const out = path.resolve(opt.out || path.join(PKG_ROOT, "dist-bundle"));
    mkdirSync(out, { recursive: true });
    writeFileSync(path.join(out, `${b.sha256}.js`), b.bytes);
    writeFileSync(path.join(out, `${b.sha256}.json`), JSON.stringify(manifest, null, 2));
    console.log(JSON.stringify({ ...manifest, dry_run: out }, null, 2));
    return;
  }
  const s3 = bucket();
  await s3.put(`${PREFIX}${b.sha256}.js`, b.bytes, "application/javascript");
  await s3.put(`${PREFIX}${b.sha256}.json`, Buffer.from(JSON.stringify(manifest, null, 2)), "application/json");
  await indexBundle(s3, manifest);
  console.log(JSON.stringify(manifest, null, 2));
  console.error(`join-bundle: published ${b.id}. Roll it with: join-bundle rollout ${b.id} rooms=<test room>`);
}

/** A published bundle's manifest by id (16 hex) or full sha256, re-verified from the stored bytes. */
async function resolveBundle(s3, idOrSha) {
  if (!/^[0-9a-f]{16}([0-9a-f]{48})?$/.test(idOrSha)) die(`'${idOrSha}' is not a bundle id (16 hex) or sha256`);
  let sha = idOrSha.length === 64 ? idOrSha : null;
  if (!sha) {
    const index = JSON.parse((await s3.get(`${PREFIX}index.json`))?.toString("utf8") || "{}");
    sha = index[idOrSha];
    if (!sha) die(`no published bundle ${idOrSha} (not in ${PREFIX}index.json)`);
  }
  const raw = await s3.get(`${PREFIX}${sha}.json`);
  if (!raw) die(`no manifest ${PREFIX}${sha}.json`);
  const manifest = JSON.parse(raw.toString("utf8"));
  const bytes = await s3.get(`${PREFIX}${sha}.js`);
  if (!bytes || sha256Hex(bytes) !== manifest.sha256) die(`stored bundle ${sha} does not match its manifest`);
  if (!verifyDigest(manifest.sha256, manifest.sig, trustedKeys())) die(`bundle ${manifest.id}: signature verifies under no trusted key`);
  return manifest;
}

async function readRollout(s3) {
  const raw = await s3.get(ROLLOUT_KEY);
  return raw ? JSON.parse(raw.toString("utf8")) : emptyRollout();
}

async function writeRollout(s3, doc) {
  const body = Buffer.from(JSON.stringify(doc, null, 2));
  // History first: the pointer never names a revision that was not kept.
  await s3.put(`${PREFIX}rollout-history/${String(doc.revision).padStart(6, "0")}.json`, body, "application/json");
  await s3.put(ROLLOUT_KEY, body, "application/json");
  console.log(JSON.stringify(doc, null, 2));
}

function meta() {
  return { updated_at: new Date().toISOString(), updated_by: os.userInfo().username };
}

async function cmdRollout(pos, opt) {
  const [target, spec] = pos;
  if (!target || !spec) die("usage: join-bundle rollout <id|baked> <rule>");
  const parsed = parseRule(spec, { name: opt.name, platforms: opt.platform, by: opt.by });
  const s3 = bucket();
  const pointer = target === "baked" ? null : pointerOf(await resolveBundle(s3, target), PREFIX);
  await writeRollout(s3, applyRule(await readRollout(s3), parsed, pointer, meta()));
}

/** publish writes index.json (id → sha256) so a person can name a bundle by its short id. */
async function indexBundle(s3, manifest) {
  const index = JSON.parse((await s3.get(`${PREFIX}index.json`))?.toString("utf8") || "{}");
  index[manifest.id] = manifest.sha256;
  await s3.put(`${PREFIX}index.json`, Buffer.from(JSON.stringify(index, null, 2)), "application/json");
}

async function cmdKeygen(opt) {
  const out = opt.out;
  if (!out || out === true) die("usage: join-bundle keygen --out FILE [--key-id ID]");
  if (existsSync(out)) die(`${out} exists; not overwriting a key`);
  const { privateKey } = generateKeyPairSync("ed25519");
  const pem = privateKey.export({ type: "pkcs8", format: "pem" }).toString();
  writeFileSync(out, pem, { mode: 0o600 });
  const id = typeof opt["key-id"] === "string" ? opt["key-id"] : `vexa-join-${new Date().toISOString().slice(0, 10)}`;
  console.log(JSON.stringify({ id, pem: publicPemOf(pem) }, null, 2));
  console.error(`join-bundle: private key written to ${out} (0600). Add the entry above to the trust file's "keys".`);
}

async function main() {
  const [cmd, ...rest] = process.argv.slice(2);
  const { pos, opt } = parseArgs(rest);
  switch (cmd) {
    case "build": return cmdBuild(opt);
    case "publish": return cmdPublish(opt);
    case "rollout": return cmdRollout(pos, opt);
    case "unroll": {
      if (!pos[0]) die("usage: join-bundle unroll <rule-name>");
      const s3 = bucket();
      return writeRollout(s3, removeRule(await readRollout(s3), pos[0], meta()));
    }
    case "rollback": {
      const s3 = bucket();
      return writeRollout(s3, rollbackAll(await readRollout(s3), meta()));
    }
    case "status": {
      console.log(JSON.stringify(await readRollout(bucket()), null, 2));
      return;
    }
    case "keygen": return cmdKeygen(opt);
    default:
      die("commands: publish · rollout · unroll · rollback · status · build · keygen (see the header of scripts/join-bundle.mjs)");
  }
}

main().catch((e) => die(e?.message || String(e)));
