/**
 * Signed code a launch runs instead of the image's own: the one way hot code reaches a bot.
 *
 * meeting-api may name a bundle (bot-hot.v1 Bundle: version, sha256, url, signature, keyId, api). Its
 * bytes are handed on only when ALL of these hold, in this order:
 *   1. `keyId` names a key in hot/keys.json, baked into this image — a launch can never add a key, so
 *      whoever can write a launch still cannot make the bot run code nobody signed;
 *   2. `url` is under one of the `bundle_urls` in that same file (scheme, host, port and path prefix; no
 *      credentials in the URL; its path ends in `<sha256>.js`), and the store answers without a redirect —
 *      so whoever can write a launch cannot point the bot at another host either. Empty: no URL is;
 *   3. the download finishes within the time and size limits;
 *   4. the bytes hash to `sha256`;
 *   5. `signature` is that key's Ed25519 signature of `<kind>-bundle.v1\n<sha256>\n<version>\n<api>`. The
 *      kind is signed too, so a capture script can never be run as the join module;
 *   6. `api` equals the one this image was built against.
 * Any failure is a typed `Fallback`: the caller runs the image's own code. It never fails the launch.
 */
import { createHash, createPublicKey, verify } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { HOT_DIR, type HotBundleSpec } from './hot-env.js';

export type BundleKind = 'join' | 'capture';

export type BundleFallback =
  | 'untrusted_key' | 'url_not_allowed' | 'download_failed' | 'too_large' | 'sha256_mismatch' | 'bad_signature'
  | 'api_mismatch' | 'load_failed' | 'missing_exports' | 'version_mismatch';

export interface BundleReport {
  /** which code runs this launch */
  source: 'bundle' | 'image';
  /** its version: the bundle's name, or "image" */
  version: string;
  sha256?: string;
  key_id?: string;
  /** the bundle meeting-api named, when it named one */
  requested?: { version: string; sha256: string };
  /** why a named bundle is not running (absent when it is, or when none was named) */
  fallback?: BundleFallback;
  fallback_detail?: string;
  load_ms: number;
}

export interface TrustedKey { id: string; ed25519_public_pem: string }
export const KEYS_FILE = join(HOT_DIR, 'keys.json');

export function readTrustedKeys(file: string = KEYS_FILE): TrustedKey[] {
  try {
    const doc = JSON.parse(readFileSync(file, 'utf8'));
    return Array.isArray(doc?.keys) ? doc.keys.filter((k: any) => typeof k?.id === 'string' && typeof k?.ed25519_public_pem === 'string') : [];
  } catch {
    return [];
  }
}

/** The bundle URL prefixes this image downloads from (hot/keys.json `bundle_urls`). */
export function readBundleUrls(file: string = KEYS_FILE): string[] {
  try {
    const doc = JSON.parse(readFileSync(file, 'utf8'));
    return Array.isArray(doc?.bundle_urls) ? doc.bundle_urls.filter((u: unknown) => typeof u === 'string') : [];
  } catch {
    return [];
  }
}

/** Why `url` may not be downloaded for a bundle of `sha256`, or null when it may. */
export function bundleUrlRefusal(url: string, sha256: string, allowed: string[]): string | null {
  let u: URL;
  try { u = new URL(url); } catch { return 'not a URL'; }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') return `scheme ${u.protocol}`;
  if (u.username || u.password) return 'credentials in the URL';
  if (!u.pathname.endsWith(`/${sha256}.js`)) return 'the path does not name this bundle';
  for (const raw of allowed) {
    let a: URL;
    try { a = new URL(raw); } catch { continue; }
    const dir = a.pathname.endsWith('/') ? a.pathname : `${a.pathname}/`;
    if (a.protocol === u.protocol && a.host === u.host && u.pathname.startsWith(dir)) return null;
  }
  return allowed.length ? `${u.protocol}//${u.host}${u.pathname} is under none of this image's bundle_urls`
    : 'this image allows no bundle URL';
}

export function bundleMessage(kind: BundleKind, sha256: string, version: string, api: number): Buffer {
  return Buffer.from(`${kind}-bundle.v1\n${sha256}\n${version}\n${api}`, 'utf8');
}

export interface LoadOptions {
  fetchImpl?: typeof fetch;
  keys?: TrustedKey[];
  bundleUrls?: string[];
  timeoutMs?: number;
  maxBytes?: number;
  now?: () => number;
  log?: (m: string) => void;
}

export class Fallback extends Error {
  constructor(readonly why: BundleFallback, detail: string) { super(detail); }
}

/** The body as it is unpacked, given up at `maxBytes`: a small file can unpack to more than the bot's memory. */
async function atMost(res: Response, maxBytes: number): Promise<Buffer> {
  const parts: Uint8Array[] = [];
  let size = 0;
  const reader = res.body!.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return Buffer.concat(parts, size);
    size += value.length;
    if (size > maxBytes) {
      void reader.cancel().catch(() => {});
      throw new Fallback('too_large', `over ${maxBytes} bytes`);
    }
    parts.push(value);
  }
}

async function verifiedBytes(kind: BundleKind, spec: HotBundleSpec, api: number, opts: LoadOptions): Promise<Buffer> {
  const key = (opts.keys ?? readTrustedKeys()).find((k) => k.id === spec.keyId);
  if (!key) throw new Fallback('untrusted_key', `key ${spec.keyId} is not one this image trusts`);
  const refused = bundleUrlRefusal(spec.url, spec.sha256, opts.bundleUrls ?? readBundleUrls());
  if (refused) throw new Fallback('url_not_allowed', refused);

  const maxBytes = opts.maxBytes ?? 8 * 1024 * 1024;
  let bytes: Buffer;
  try {
    const res = await (opts.fetchImpl ?? fetch)(spec.url, {
      signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000),
      redirect: 'error',             // a redirect would leave the allowed prefix: refused, never followed
    });
    if (!res.ok) throw new Fallback('download_failed', `HTTP ${res.status}`);
    const declared = Number(res.headers?.get?.('content-length') ?? 0);
    if (declared > maxBytes) throw new Fallback('too_large', `${declared} bytes > ${maxBytes}`);
    bytes = await atMost(res, maxBytes);
  } catch (e) {
    if (e instanceof Fallback) throw e;
    throw new Fallback('download_failed', (e as Error)?.message ?? String(e));
  }

  const got = createHash('sha256').update(bytes).digest('hex');
  if (got !== spec.sha256) throw new Fallback('sha256_mismatch', `the bytes hash to ${got}`);

  let ok = false;
  try {
    ok = verify(null, bundleMessage(kind, spec.sha256, spec.version, spec.api), createPublicKey(key.ed25519_public_pem),
      Buffer.from(spec.signature, 'base64'));
  } catch (e) {
    throw new Fallback('bad_signature', (e as Error)?.message ?? String(e));
  }
  if (!ok) throw new Fallback('bad_signature', `not a signature of key ${spec.keyId}`);

  if (spec.api !== api) {
    throw new Fallback('api_mismatch', `bundle api ${spec.api}, this image is built for ${api}`);
  }
  return bytes;
}

/**
 * Run `spec` when it passes every check and `use` accepts its bytes; else `image`. Never throws.
 * `use` turns the verified bytes into what the caller runs, or throws a `Fallback`.
 */
export async function loadBundle<T>(
  kind: BundleKind, spec: HotBundleSpec | undefined, api: number, image: T, use: (bytes: Buffer, spec: HotBundleSpec) => T,
  opts: LoadOptions = {},
): Promise<{ value: T; report: BundleReport }> {
  const now = opts.now ?? Date.now;
  const log = opts.log ?? ((m: string) => console.log(m));
  const started = now();
  if (!spec) return { value: image, report: { source: 'image', version: 'image', load_ms: 0 } };
  const requested = { version: spec.version, sha256: spec.sha256 };
  try {
    const bytes = await verifiedBytes(kind, spec, api, opts);
    let value: T;
    try { value = use(bytes, spec); } catch (e) {
      throw e instanceof Fallback ? e : new Fallback('load_failed', (e as Error)?.message ?? String(e));
    }
    const load_ms = now() - started;
    log(`[bot-hot] ${kind}: running ${spec.version} (sha256 ${spec.sha256.slice(0, 12)}, key ${spec.keyId}, ${bytes.length} bytes, ${load_ms} ms)`);
    return { value, report: { source: 'bundle', version: spec.version, sha256: spec.sha256, key_id: spec.keyId, requested, load_ms } };
  } catch (e) {
    const fallback: BundleFallback = e instanceof Fallback ? e.why : 'load_failed';
    const fallback_detail = ((e as Error)?.message ?? String(e)).slice(0, 300);
    log(`[bot-hot] ${kind}: FALLBACK to the image's own: ${fallback} (${fallback_detail}); requested ${spec.version} sha256 ${spec.sha256.slice(0, 12)}`);
    return { value: image, report: { source: 'image', version: 'image', requested, fallback, fallback_detail, load_ms: now() - started } };
  }
}
