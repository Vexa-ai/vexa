#!/usr/bin/env node
/**
 * join-bundle — publish @vexa/join as a signed bundle and choose, per launch, which bundle, join_policy and
 * bot rule bots run. No image build, CI run or rollout is involved: meeting-api reads the rollout document
 * on its next spawn (≤ 30 s cache) and hands each bot its choice in the invocation.
 *
 *   join-bundle keygen  --id <key-id> --out <dir>
 *   join-bundle build   [--version <name>]                       build + hash locally (dist-bundle/), no upload
 *   join-bundle publish --key <private.pem> --key-id <id> [--version <name>] [--note "..."]
 *   join-bundle rollout --default <version|baked> [--policy <json|@file>] [--bots <json|@file>] [--note "..."]
 *   join-bundle rollout --variant <name> [--bundle <version|baked>] [--policy …] [--bots …] [--percent 0-100]
 *                       [--test-rooms] [--users 1,2] [--workspaces w1,w2] [--platforms google_meet,teams] [--note …]
 *   join-bundle rollout --remove <variant>
 *   join-bundle rollout --add-test-room <platform>:<native_meeting_id> | --remove-test-room <platform>:<id>
 *   join-bundle rollback [--to-rev <n>]                          make an earlier revision current again (a new rev)
 *   join-bundle status                                           print the current rollout document
 *
 * Storage: the deployment's object store, prefix join-bundles/ (default bucket vexa-recordings, the one
 * meeting-api already writes recordings to):
 *   join-bundles/bundles/<sha256>.js     the bundle (CommonJS, playwright external)
 *   join-bundles/bundles/<sha256>.json   its manifest (version, sha256, api, signature, key_id, source)
 *   join-bundles/rollout.json            the rollout document meeting-api reads (join-rollout.v1)
 *   join-bundles/rollouts/rev-<n>.json   every revision ever written (history; rollback reads it)
 * Env: JOIN_BUNDLE_BUCKET (default vexa-recordings), JOIN_BUNDLE_S3_ENDPOINT (or S3_ENDPOINT), and the usual
 * AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (or an aws profile). Uses the `aws` CLI.
 *
 * Signature: Ed25519 over the UTF-8 message `join-bundle.v1\n<sha256>\n<version>\n<api>`. The bot accepts
 * only keys baked into its image (services/bot/join-bundle-keys.json).
 */
import { createHash, generateKeyPairSync, createPrivateKey, createPublicKey, sign as edSign } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync, existsSync, mkdtempSync, rmSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { tmpdir, hostname, userInfo } from "node:os";
import Module, { createRequire } from "node:module";

const HERE = dirname(fileURLToPath(import.meta.url));
const PKG = resolve(HERE, "..");
const require = createRequire(join(PKG, "package.json"));
const PREFIX = "join-bundles/";
const BUCKET = process.env.JOIN_BUNDLE_BUCKET || "vexa-recordings";
const ENDPOINT = process.env.JOIN_BUNDLE_S3_ENDPOINT || process.env.S3_ENDPOINT || "";
const BOT_RULE_KINDS = ["own", "company", "guest"];
const COMPANY_USE = ["all", "admins", "none"];

// ── args ───────────────────────────────────────────────────────────────────────────────────────
function parseArgs(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith("--")) { out._.push(a); continue; }
    const k = a.slice(2);
    const next = argv[i + 1];
    if (next === undefined || next.startsWith("--")) out[k] = true;
    else { out[k] = out[k] === undefined ? next : [].concat(out[k], next); i++; }
  }
  return out;
}
const die = (msg) => { console.error(`join-bundle: ${msg}`); process.exit(2); };
const jsonArg = (v, what) => {
  if (v === undefined) return undefined;
  const text = String(v).startsWith("@") ? readFileSync(String(v).slice(1), "utf8") : String(v);
  try { return JSON.parse(text); } catch (e) { die(`${what} is not JSON: ${e.message}`); }
};
const list = (v) => (v === undefined || v === true ? undefined : String(v).split(",").map((x) => x.trim()).filter(Boolean));

// ── object store (aws CLI) ─────────────────────────────────────────────────────────────────────
function aws(args, input) {
  const full = ["s3", ...args, ...(ENDPOINT ? ["--endpoint-url", ENDPOINT] : [])];
  return execFileSync("aws", full, { input, stdio: input === undefined ? ["ignore", "pipe", "pipe"] : ["pipe", "pipe", "pipe"] });
}
function s3Put(key, file, contentType) {
  aws(["cp", file, `s3://${BUCKET}/${key}`, "--content-type", contentType, "--only-show-errors"]);
}
function s3Get(key) {
  try { return aws(["cp", `s3://${BUCKET}/${key}`, "-", "--only-show-errors"]); }
  catch (e) {
    const err = String(e.stderr || e.message);
    if (/404|Not Found|NoSuchKey|does not exist/i.test(err)) return null;
    throw new Error(`reading s3://${BUCKET}/${key}: ${err.trim()}`);
  }
}
function s3PutJson(key, obj) {
  const dir = mkdtempSync(join(tmpdir(), "join-bundle-"));
  try {
    const f = join(dir, "doc.json");
    writeFileSync(f, JSON.stringify(obj, null, 2) + "\n");
    s3Put(key, f, "application/json");
  } finally { rmSync(dir, { recursive: true, force: true }); }
}

// ── the module, compiled from src (same code the bot will run) ────────────────────────────────
function esbuild() {
  try { return require("esbuild"); } catch { die("esbuild is not installed (pnpm install in the repo)"); }
}
function compile(entry, version) {
  const r = esbuild().buildSync({
    entryPoints: [join(PKG, entry)], bundle: true, platform: "node", format: "cjs", target: "node20",
    write: false, minify: false, sourcemap: false, legalComments: "none", logLevel: "silent",
    external: ["playwright", "playwright-core", "playwright-extra", "puppeteer-extra-plugin-stealth"],
    define: version ? { __JOIN_BUNDLE_VERSION__: JSON.stringify(version) } : {},
    banner: { js: `/* @vexa/join bundle ${version || "(dev)"} */` },
  });
  return Buffer.from(r.outputFiles[0].contents);
}
function load(code, filename) {
  const m = new Module(filename);
  m.filename = filename;
  m.paths = Module._nodeModulePaths(PKG);
  m._compile(code.toString("utf8"), filename);
  return m.exports;
}
let _policyMod;
function policyModule() {
  if (!_policyMod) _policyMod = load(compile("src/policy.ts"), join(PKG, "src", "policy.cli.js"));
  return _policyMod;
}

function gitSource() {
  const g = (...a) => { try { return execFileSync("git", ["-C", PKG, ...a], { stdio: ["ignore", "pipe", "ignore"] }).toString().trim(); } catch { return ""; } };
  const commit = g("rev-parse", "HEAD");
  const dirty = g("status", "--porcelain", "--", ".") !== "";
  return { repo: "Vexa-ai/vexa", path: "core/meetings/modules/join", commit, dirty, branch: g("rev-parse", "--abbrev-ref", "HEAD") };
}
function defaultVersion(src) {
  const d = new Date().toISOString().replace(/[-:]/g, "").slice(0, 13).replace("T", "-");
  return `${d}-${(src.commit || "nogit").slice(0, 8)}${src.dirty ? "-dirty" : ""}`;
}
const message = (sha256, version, api) => Buffer.from(`join-bundle.v1\n${sha256}\n${version}\n${api}`, "utf8");

function build(args) {
  const src = gitSource();
  const version = typeof args.version === "string" ? args.version : defaultVersion(src);
  if (!/^[A-Za-z0-9._-]{1,120}$/.test(version)) die(`--version must be 1-120 of [A-Za-z0-9._-]: ${version}`);
  const code = compile("src/index.ts", version);
  const sha256 = createHash("sha256").update(code).digest("hex");
  // load it once, the way the bot will: proves it evaluates and reads its API version
  const dir = mkdtempSync(join(tmpdir(), "join-bundle-"));
  let api;
  try {
    const mod = load(code, join(PKG, "src", `bundle-${sha256.slice(0, 12)}.js`));
    api = mod.JOIN_API_VERSION;
    if (!Number.isInteger(api)) die("the bundle exports no JOIN_API_VERSION");
    if (mod.JOIN_BUNDLE_VERSION !== version) die(`the bundle reports version ${mod.JOIN_BUNDLE_VERSION}, expected ${version}`);
  } finally { rmSync(dir, { recursive: true, force: true }); }
  const out = join(PKG, "dist-bundle");
  mkdirSync(out, { recursive: true });
  const file = join(out, `${sha256}.js`);
  writeFileSync(file, code);
  return { version, sha256, size: code.length, api, file, source: src };
}

// ── rollout document ──────────────────────────────────────────────────────────────────────────
function emptyRollout() {
  return { schema: "join-rollout.v1", rev: 0, bundles: {}, default: { bundle: "baked" }, variants: [], test_rooms: [] };
}
function readRollout() {
  const raw = s3Get(PREFIX + "rollout.json");
  if (!raw) return emptyRollout();
  const doc = JSON.parse(raw.toString("utf8"));
  if (doc.schema !== "join-rollout.v1") die(`rollout.json has schema ${doc.schema}`);
  return doc;
}
function checkPolicy(p, where) {
  if (p === undefined || p === null) return p;
  const { problems } = policyModule().normalizeJoinPolicy(p);
  if (problems.length) die(`${where}: ${problems.join("; ")}`);
  return p;
}
function checkBots(b, where) {
  if (b === undefined || b === null) return b;
  if (typeof b !== "object" || Array.isArray(b)) die(`${where}: the bot rule is an object`);
  for (const k of Object.keys(b)) if (!["order", "company_use"].includes(k)) die(`${where}: unknown field ${k}`);
  if (b.order !== undefined) {
    if (!Array.isArray(b.order) || !b.order.length || b.order.some((x) => !BOT_RULE_KINDS.includes(x)) || new Set(b.order).size !== b.order.length) {
      die(`${where}.order: a non-empty list of distinct ${BOT_RULE_KINDS.join("|")}`);
    }
  }
  if (b.company_use !== undefined && !COMPANY_USE.includes(b.company_use)) die(`${where}.company_use: ${COMPANY_USE.join("|")}`);
  return b;
}
function checkBundleRef(doc, v, where) {
  if (v === undefined || v === "baked") return v;
  if (!doc.bundles[v]) die(`${where}: no published bundle named ${v} (join-bundle status lists them)`);
  return v;
}
function validate(doc) {
  checkBundleRef(doc, doc.default?.bundle, "default.bundle");
  checkPolicy(doc.default?.policy, "default.policy");
  checkBots(doc.default?.bots, "default.bots");
  const names = new Set();
  for (const v of doc.variants) {
    if (!/^[A-Za-z0-9._-]{1,60}$/.test(v.name || "")) die(`variant name ${v.name}`);
    if (names.has(v.name)) die(`two variants named ${v.name}`);
    names.add(v.name);
    if (!Number.isInteger(v.percent) || v.percent < 0 || v.percent > 100) die(`variant ${v.name}: percent 0..100`);
    checkBundleRef(doc, v.bundle, `variant ${v.name}.bundle`);
    checkPolicy(v.policy, `variant ${v.name}.policy`);
    checkBots(v.bots, `variant ${v.name}.bots`);
    const m = v.match || {};
    if (!(m.test_rooms || m.users?.length || m.workspaces?.length || m.everyone)) {
      die(`variant ${v.name}: match at least one of --test-rooms, --users, --workspaces (or --everyone)`);
    }
  }
}
function writeRollout(doc, note) {
  validate(doc);
  doc.rev = (doc.rev || 0) + 1;
  doc.updated_at = new Date().toISOString();
  doc.updated_by = `${userInfo().username}@${hostname()}`;
  doc.note = note || null;
  s3PutJson(`${PREFIX}rollouts/rev-${doc.rev}.json`, doc);   // history first: rollback can always find it
  s3PutJson(`${PREFIX}rollout.json`, doc);
  return doc;
}

// ── commands ───────────────────────────────────────────────────────────────────────────────────
const commands = {
  keygen(args) {
    const id = args.id; const out = args.out;
    if (typeof id !== "string" || typeof out !== "string") die("keygen --id <key-id> --out <dir>");
    const { publicKey, privateKey } = generateKeyPairSync("ed25519");
    mkdirSync(out, { recursive: true, mode: 0o700 });
    const priv = join(out, `${id}.private.pem`);
    if (existsSync(priv)) die(`${priv} exists`);
    writeFileSync(priv, privateKey.export({ type: "pkcs8", format: "pem" }), { mode: 0o600 });
    const pub = publicKey.export({ type: "spki", format: "pem" }).toString();
    writeFileSync(join(out, `${id}.public.pem`), pub);
    console.log(JSON.stringify({ id, private_key_file: priv, trusted_key_entry: { id, ed25519_public_pem: pub } }, null, 2));
    console.error("Add trusted_key_entry to core/meetings/services/bot/join-bundle-keys.json (the bot image trusts only those keys).");
  },

  build(args) {
    const b = build(args);
    console.log(JSON.stringify({ version: b.version, sha256: b.sha256, size: b.size, api: b.api, file: b.file, source: b.source }, null, 2));
  },

  publish(args) {
    if (typeof args.key !== "string" || typeof args["key-id"] !== "string") die("publish --key <private.pem> --key-id <id>");
    const key = createPrivateKey(readFileSync(args.key));
    const b = build(args);
    const signature = edSign(null, message(b.sha256, b.version, b.api), key).toString("base64");
    const manifest = {
      schema: "join-bundle.v1", version: b.version, sha256: b.sha256, size: b.size, api: b.api,
      key: `${PREFIX}bundles/${b.sha256}.js`, signature, key_id: args["key-id"],
      public_key_pem: createPublicKey(key).export({ type: "spki", format: "pem" }).toString(),
      source: b.source, published_at: new Date().toISOString(), published_by: `${userInfo().username}@${hostname()}`,
      note: typeof args.note === "string" ? args.note : null,
    };
    s3Put(manifest.key, b.file, "application/javascript");
    s3PutJson(`${PREFIX}bundles/${b.sha256}.json`, manifest);
    const doc = readRollout();
    if (doc.bundles[b.version] && doc.bundles[b.version].sha256 !== b.sha256) die(`a different bundle is already published as ${b.version}`);
    const { public_key_pem, ...entry } = manifest;
    doc.bundles[b.version] = entry;
    writeRollout(doc, `publish ${b.version}${manifest.note ? `: ${manifest.note}` : ""}`);
    console.log(JSON.stringify({ published: b.version, sha256: b.sha256, api: b.api, key_id: manifest.key_id,
      object: `s3://${BUCKET}/${manifest.key}`, rollout_rev: doc.rev,
      next: `join-bundle rollout --variant <name> --bundle ${b.version} --test-rooms --percent 100` }, null, 2));
  },

  rollout(args) {
    const doc = readRollout();
    const note = typeof args.note === "string" ? args.note : undefined;
    let what;
    if (args.default !== undefined) {
      doc.default = { bundle: checkBundleRef(doc, String(args.default), "--default"),
        ...(args.policy !== undefined ? { policy: checkPolicy(jsonArg(args.policy, "--policy"), "--policy") } : doc.default?.policy ? { policy: doc.default.policy } : {}),
        ...(args.bots !== undefined ? { bots: checkBots(jsonArg(args.bots, "--bots"), "--bots") } : doc.default?.bots ? { bots: doc.default.bots } : {}) };
      what = `default → ${doc.default.bundle}`;
    } else if (typeof args.variant === "string") {
      const prev = doc.variants.find((v) => v.name === args.variant) || { name: args.variant, percent: 0, match: {} };
      const v = { ...prev, match: { ...(prev.match || {}) } };
      if (args.bundle !== undefined) v.bundle = checkBundleRef(doc, String(args.bundle), "--bundle");
      if (args.policy !== undefined) v.policy = checkPolicy(jsonArg(args.policy, "--policy"), "--policy");
      if (args.bots !== undefined) v.bots = checkBots(jsonArg(args.bots, "--bots"), "--bots");
      if (args.percent !== undefined) v.percent = Number(args.percent);
      if (args["test-rooms"]) v.match.test_rooms = true;
      if (args["no-test-rooms"]) delete v.match.test_rooms;
      if (args.everyone) v.match.everyone = true;
      if (list(args.users)) v.match.users = list(args.users).map(Number);
      if (list(args.workspaces)) v.match.workspaces = list(args.workspaces);
      if (list(args.platforms)) v.match.platforms = list(args.platforms);
      // a variant keeps its place: the first match wins, so order is precedence
      const at = doc.variants.findIndex((x) => x.name === v.name);
      if (at >= 0) doc.variants[at] = v; else doc.variants.push(v);
      what = `variant ${v.name} → bundle ${v.bundle ?? "(default's)"}, ${v.percent}% of ${JSON.stringify(v.match)}`;
    } else if (typeof args.remove === "string") {
      if (!doc.variants.some((v) => v.name === args.remove)) die(`no variant ${args.remove}`);
      doc.variants = doc.variants.filter((v) => v.name !== args.remove);
      what = `removed variant ${args.remove}`;
    } else if (typeof args["add-test-room"] === "string" || typeof args["remove-test-room"] === "string") {
      const raw = args["add-test-room"] || args["remove-test-room"];
      const [platform, ...rest] = String(raw).split(":");
      const id = rest.join(":");
      if (!platform || !id) die("a test room is <platform>:<native_meeting_id>");
      doc.test_rooms = (doc.test_rooms || []).filter((r) => !(r.platform === platform && r.native_meeting_id === id));
      if (args["add-test-room"]) doc.test_rooms.push({ platform, native_meeting_id: id });
      what = `${args["add-test-room"] ? "added" : "removed"} test room ${platform}:${id}`;
    } else {
      die("rollout needs --default, --variant, --remove, --add-test-room or --remove-test-room");
    }
    const out = writeRollout(doc, note || what);
    console.log(`rollout rev ${out.rev}: ${what}`);
  },

  rollback(args) {
    const doc = readRollout();
    const to = args["to-rev"] !== undefined ? Number(args["to-rev"]) : doc.rev - 1;
    if (!Number.isInteger(to) || to < 1 || to >= doc.rev) die(`--to-rev must be 1..${doc.rev - 1}`);
    const raw = s3Get(`${PREFIX}rollouts/rev-${to}.json`);
    if (!raw) die(`revision ${to} is not in the history`);
    const old = JSON.parse(raw.toString("utf8"));
    // the bundles catalog only grows: a rollback changes which bundles run, never forgets one
    const next = { ...old, rev: doc.rev, bundles: { ...old.bundles, ...doc.bundles } };
    const out = writeRollout(next, `rollback to rev ${to}`);
    console.log(`rollout rev ${out.rev}: back to rev ${to} (default ${out.default.bundle}; variants ${out.variants.map((v) => `${v.name} ${v.percent}%`).join(", ") || "none"})`);
  },

  status() {
    console.log(JSON.stringify(readRollout(), null, 2));
  },
};

const args = parseArgs(process.argv.slice(2));
const cmd = args._[0];
if (!commands[cmd]) {
  console.error(readFileSync(fileURLToPath(import.meta.url), "utf8").split("*/")[0].split("\n").slice(1, 15).map((l) => l.replace(/^ \* ?/, "")).join("\n"));
  process.exit(cmd ? 2 : 0);
}
try { commands[cmd](args); } catch (e) { die(e.message || String(e)); }
