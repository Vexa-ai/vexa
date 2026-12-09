/**
 * The join bundle: @vexa/join built into one signed CommonJS file a running bot can load instead of
 * the copy baked into its image (core/meetings/services/bot/src/join-module.ts loads and verifies it).
 *
 * Everything here is a pure function or a thin S3 call, so scripts/join-bundle.test.mjs covers it
 * without a bucket:
 *   - buildBundle: esbuild, with playwright and its plugins left to the image (the bot's own copy);
 *   - the signature: ed25519 over `vexa-join-bundle.v1\n<sha256 hex>\n`, so a signature names exactly
 *     one content hash;
 *   - the rollout document (join-rollout.v1): which bundle a new bot gets. meeting-api reads it on
 *     every spawn (bot_spawn/join_bundle.py) and applies the same rules;
 *   - a SigV4 S3 client for PUT/GET on an S3-compatible bucket (Linode Object Storage, MinIO).
 */
import { createHash, createHmac, createPrivateKey, createPublicKey, sign, verify } from "node:crypto";
import { createRequire } from "node:module";
import path from "node:path";

export const BUNDLE_SCHEMA = "join-bundle.v1";
export const ROLLOUT_SCHEMA = "join-rollout.v1";
/** The packages the bot image provides; the bundle requires them from the bot's own node_modules. */
export const EXTERNALS = ["playwright", "playwright-core", "playwright-extra", "puppeteer-extra-plugin-stealth"];

export function sha256Hex(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

/** The id people type: the first 16 hex characters of the bundle's sha256. */
export function bundleIdOf(sha256) {
  if (!/^[0-9a-f]{64}$/.test(sha256)) throw new Error(`not a sha256: ${sha256}`);
  return sha256.slice(0, 16);
}

/** The bytes a signature covers. The bot rebuilds the same string from the hash it computed itself. */
export function signedMessage(sha256) {
  return Buffer.from(`vexa-join-bundle.v1\n${sha256}\n`, "utf8");
}

export function signDigest(sha256, privateKeyPem) {
  const key = createPrivateKey(privateKeyPem);
  if (key.asymmetricKeyType !== "ed25519") throw new Error(`signing key is ${key.asymmetricKeyType}, not ed25519`);
  return sign(null, signedMessage(sha256), key).toString("base64");
}

/** Which trusted key verifies this signature, or null. `keys` is the bot's trust file's list. */
export function verifyDigest(sha256, sigB64, keys) {
  for (const k of keys) {
    try {
      if (verify(null, signedMessage(sha256), createPublicKey(k.pem), Buffer.from(sigB64, "base64"))) return k.id;
    } catch { /* a malformed key or signature verifies nothing */ }
  }
  return null;
}

/** The public half of a private key, as SPKI PEM — what goes into the bot's trust file. */
export function publicPemOf(privateKeyPem) {
  return createPublicKey(createPrivateKey(privateKeyPem)).export({ type: "spki", format: "pem" }).toString();
}

/** Build src/index.ts into one CommonJS file. Returns the bytes; deterministic for the same tree. */
export async function buildBundle({ pkgRoot, banner }) {
  const esbuild = await import("esbuild");
  const out = await esbuild.build({
    entryPoints: [path.join(pkgRoot, "src", "index.ts")],
    bundle: true,
    platform: "node",
    format: "cjs",
    target: "node22",
    external: EXTERNALS,
    write: false,
    minify: false,
    sourcemap: false,
    legalComments: "inline",
    banner: banner ? { js: banner } : undefined,
    logLevel: "silent",
  });
  if (out.errors.length) throw new Error(`esbuild: ${out.errors.map((e) => e.text).join("; ")}`);
  return Buffer.from(out.outputFiles[0].contents);
}

/**
 * Evaluate a bundle the way the bot does: CommonJS, with `require` resolving from `requireFrom`
 * (a file inside the package that owns the externals). Used here to read the bundle's
 * JOIN_API_VERSION and check its surface before anything is signed.
 */
export function evaluateBundle(source, { requireFrom, filename = "join-bundle.js" }) {
  const req = createRequire(requireFrom);
  const module = { exports: {} };
  const fn = new Function("exports", "require", "module", "__filename", "__dirname", source);
  fn(module.exports, req, module, filename, path.dirname(filename));
  return module.exports;
}

// ── the rollout document ────────────────────────────────────────────────────────────────────────

export function emptyRollout() {
  return { schema: ROLLOUT_SCHEMA, revision: 0, default: null, rules: [] };
}

const LIST_KEYS = { rooms: "rooms", users: "users", workspaces: "workspaces" };

/**
 * Parse the rule argument of `join-bundle rollout <id> <rule>`:
 *   default                  every spawn no rule matches
 *   percent=N                N% of spawns (by meeting id; --by user for a person's every meeting)
 *   rooms=a,b | users=1,2 | workspaces=w1,w2
 * Options: name (replaces the rule of that name), platforms (a filter), by.
 */
export function parseRule(spec, { name, platforms, by } = {}) {
  if (spec === "default") return { kind: "default" };
  const m = /^([a-z]+)=(.+)$/.exec(spec || "");
  if (!m) throw new Error(`rule '${spec}': expected default, percent=N, rooms=…, users=… or workspaces=…`);
  const [, key, value] = m;
  const rule = { name: name || key };
  if (key === "percent") {
    const n = Number(value);
    if (!Number.isInteger(n) || n < 0 || n > 100) throw new Error(`percent=${value}: an integer 0–100`);
    rule.percent = n;
  } else if (LIST_KEYS[key]) {
    const items = value.split(",").map((s) => s.trim()).filter(Boolean);
    if (!items.length) throw new Error(`${key}= names nobody`);
    if (key === "users" && items.some((u) => !/^\d+$/.test(u))) throw new Error(`users= takes numeric user ids`);
    rule.match = { [key]: key === "users" ? items.map(Number) : items };
  } else {
    throw new Error(`rule key '${key}': expected percent, rooms, users or workspaces`);
  }
  if (platforms) rule.platforms = String(platforms).split(",").map((s) => s.trim()).filter(Boolean);
  if (by) {
    if (by !== "meeting" && by !== "user") throw new Error(`--by ${by}: meeting or user`);
    rule.by = by;
  }
  return { kind: "rule", rule };
}

/** The pointer a rule or the default carries: enough for meeting-api to hand a bot its bundle. */
export function pointerOf(manifest, prefix) {
  return { id: manifest.id, sha256: manifest.sha256, sig: manifest.sig, key: `${prefix}${manifest.sha256}.js` };
}

/** A new rollout document with `parsed` applied for `pointer` (null = the baked-in join). */
export function applyRule(doc, parsed, pointer, meta = {}) {
  const next = structuredClone(doc ?? emptyRollout());
  next.schema = ROLLOUT_SCHEMA;
  next.revision = (next.revision || 0) + 1;
  if (parsed.kind === "default") {
    next.default = pointer;
  } else {
    const rule = { ...parsed.rule, bundle: pointer };
    const at = next.rules.findIndex((r) => r.name === rule.name);
    if (at >= 0) next.rules[at] = rule; else next.rules.push(rule);
  }
  Object.assign(next, meta);
  return next;
}

export function removeRule(doc, name, meta = {}) {
  const next = structuredClone(doc ?? emptyRollout());
  const before = next.rules.length;
  next.rules = next.rules.filter((r) => r.name !== name);
  if (next.rules.length === before) throw new Error(`no rule named '${name}'`);
  next.revision = (next.revision || 0) + 1;
  Object.assign(next, meta);
  return next;
}

/** Every bot back on the baked-in join: no default bundle, no rules. */
export function rollbackAll(doc, meta = {}) {
  const next = structuredClone(doc ?? emptyRollout());
  next.default = null;
  next.rules = [];
  next.revision = (next.revision || 0) + 1;
  Object.assign(next, meta);
  return next;
}

// ── a minimal S3 client (SigV4, path-style) ─────────────────────────────────────────────────────

function hmac(key, data) {
  return createHmac("sha256", key).update(data).digest();
}

function encodeKey(key) {
  return key.split("/").map((p) => encodeURIComponent(p)).join("/");
}

/** Sign one request. Exported for the test's known-answer check. */
export function sigv4Headers({ method, url, region, accessKey, secretKey, body, now = new Date(), extra = {} }) {
  const u = new URL(url);
  const amzDate = now.toISOString().replace(/[:-]|\.\d{3}/g, "");
  const date = amzDate.slice(0, 8);
  const payloadHash = sha256Hex(body ?? Buffer.alloc(0));
  const headers = { host: u.host, "x-amz-content-sha256": payloadHash, "x-amz-date": amzDate, ...extra };
  const names = Object.keys(headers).map((h) => h.toLowerCase()).sort();
  const canonicalHeaders = names.map((n) => `${n}:${String(headers[n]).trim()}\n`).join("");
  const signedHeaders = names.join(";");
  const canonicalRequest = [method, u.pathname, u.searchParams.toString(), canonicalHeaders, signedHeaders, payloadHash].join("\n");
  const scope = `${date}/${region}/s3/aws4_request`;
  const toSign = ["AWS4-HMAC-SHA256", amzDate, scope, sha256Hex(Buffer.from(canonicalRequest))].join("\n");
  const kSigning = hmac(hmac(hmac(hmac(`AWS4${secretKey}`, date), region), "s3"), "aws4_request");
  const signature = createHmac("sha256", kSigning).update(toSign).digest("hex");
  return {
    ...headers,
    authorization: `AWS4-HMAC-SHA256 Credential=${accessKey}/${scope}, SignedHeaders=${signedHeaders}, Signature=${signature}`,
  };
}

export function s3Client({ endpoint, bucket, region = "us-east-1", accessKey, secretKey, fetchImpl = globalThis.fetch }) {
  if (!endpoint || !bucket || !accessKey || !secretKey) {
    throw new Error("S3 needs JOIN_BUNDLE_S3_ENDPOINT, JOIN_BUNDLE_S3_BUCKET, JOIN_BUNDLE_S3_ACCESS_KEY and JOIN_BUNDLE_S3_SECRET_KEY");
  }
  const base = endpoint.replace(/\/+$/, "");
  const urlOf = (key) => `${base}/${bucket}/${encodeKey(key)}`;
  return {
    urlOf,
    async put(key, body, contentType) {
      const url = urlOf(key);
      const headers = sigv4Headers({ method: "PUT", url, region, accessKey, secretKey, body, extra: { "content-type": contentType } });
      const res = await fetchImpl(url, { method: "PUT", headers, body });
      if (!res.ok) throw new Error(`PUT ${key}: HTTP ${res.status} ${await res.text().catch(() => "")}`.trim());
    },
    /** The object's bytes, or null when there is none. */
    async get(key) {
      const url = urlOf(key);
      const headers = sigv4Headers({ method: "GET", url, region, accessKey, secretKey });
      const res = await fetchImpl(url, { method: "GET", headers });
      if (res.status === 404) return null;
      if (!res.ok) throw new Error(`GET ${key}: HTTP ${res.status} ${await res.text().catch(() => "")}`.trim());
      return Buffer.from(await res.arrayBuffer());
    },
  };
}
