/**
 * Which @vexa/join this launch runs: a signed bundle named by the invocation, or the module baked into
 * the image.
 *
 * meeting-api may name a bundle in `inv.joinBundle` (invocation.v1 JoinBundle: version, sha256, url,
 * signature, keyId, api). The bot runs it only when ALL of these hold, in this order:
 *   1. `keyId` names a key in join-bundle-keys.json, baked into this image — an invocation can never add
 *      a key, so whoever can write an invocation still cannot make the bot run code nobody signed;
 *   2. `url` is under one of the `bundle_urls` in that same file (scheme, host, port and path prefix; no
 *      credentials in the URL; its path ends in `<sha256>.js`), and the store answers without a redirect —
 *      so whoever can write an invocation cannot point the bot at another host either. Empty: no URL is;
 *   3. the download finishes within the time and size limits;
 *   4. the bytes hash to `sha256`;
 *   5. `signature` is that key's Ed25519 signature of `join-bundle.v1\n<sha256>\n<version>\n<api>`;
 *   6. `api` equals the JOIN_API_VERSION of the baked module (the surface this bot was built against);
 *   7. the bundle evaluates, exports every function the bot calls, and reports the version it was named.
 * Any failure runs the baked module instead. It never fails the launch, and the reason is kept in the
 * report (lifecycle.v1 `join_bundle` on every event → meetings.data.join_bundle) and in the log.
 *
 * Loaded with the baked package's own resolution paths, so the bundle's `playwright` is the image's.
 */
import { createHash, createPublicKey, verify } from 'node:crypto';
import Module, { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as baked from '@vexa/join';
import type { Invocation } from './config.js';

export type JoinModule = typeof baked;

/** What the bot needs from a join module; a bundle missing any of these is not used. */
export const REQUIRED_EXPORTS = [
  'joinMeeting', 'AdmissionError',
  'leaveGoogleMeet', 'leaveMicrosoftTeams', 'leaveZoomMeeting', 'leaveJitsiMeeting',
  'startGoogleRemovalMonitor', 'startTeamsRemovalMonitor', 'startZoomRemovalMonitor', 'startJitsiRemovalMonitor',
  'stopZoomIncomingVideo', 'JOIN_API_VERSION', 'JOIN_BUNDLE_VERSION',
] as const;

export type JoinBundleFallback =
  | 'untrusted_key' | 'url_not_allowed' | 'download_failed' | 'too_large' | 'sha256_mismatch' | 'bad_signature'
  | 'api_mismatch' | 'load_failed' | 'missing_exports' | 'version_mismatch';

export interface JoinBundleReport {
  /** which module runs this launch */
  source: 'bundle' | 'baked';
  /** its version: the bundle's name, or "baked" */
  version: string;
  sha256?: string;
  key_id?: string;
  /** the bundle meeting-api named, when it named one */
  requested?: { version: string; sha256: string };
  /** why a named bundle is not running (absent when it is, or when none was named) */
  fallback?: JoinBundleFallback;
  fallback_detail?: string;
  load_ms: number;
}

export interface TrustedKey { id: string; ed25519_public_pem: string }

const HERE = dirname(fileURLToPath(import.meta.url));
/** dist/ or src/ → the package root, where the keys file sits beside package.json */
export const KEYS_FILE = join(HERE, '..', 'join-bundle-keys.json');

export function readTrustedKeys(file: string = KEYS_FILE): TrustedKey[] {
  try {
    const doc = JSON.parse(readFileSync(file, 'utf8'));
    return Array.isArray(doc?.keys) ? doc.keys.filter((k: any) => typeof k?.id === 'string' && typeof k?.ed25519_public_pem === 'string') : [];
  } catch {
    return [];
  }
}

/** The bundle URL prefixes this image downloads from (join-bundle-keys.json `bundle_urls`), parsed. */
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

export function bundleMessage(sha256: string, version: string, api: number): Buffer {
  return Buffer.from(`join-bundle.v1\n${sha256}\n${version}\n${api}`, 'utf8');
}

/** The directory node resolves the baked @vexa/join's own dependencies from. */
function bakedPackageDir(): string {
  const req = createRequire(import.meta.url);
  return dirname(dirname(req.resolve('@vexa/join')));   // …/join/dist/index.js → …/join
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

class Fallback extends Error {
  constructor(readonly why: JoinBundleFallback, detail: string) { super(detail); }
}

export async function loadJoinModule(
  inv: Pick<Invocation, 'joinBundle'>, opts: LoadOptions = {},
): Promise<{ join: JoinModule; report: JoinBundleReport }> {
  const now = opts.now ?? Date.now;
  const log = opts.log ?? ((m: string) => console.log(m));
  const started = now();
  const spec = inv.joinBundle;
  if (!spec) {
    return { join: baked, report: { source: 'baked', version: 'baked', load_ms: 0 } };
  }
  const requested = { version: spec.version, sha256: spec.sha256 };
  try {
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
      bytes = Buffer.from(await res.arrayBuffer());
    } catch (e) {
      if (e instanceof Fallback) throw e;
      throw new Fallback('download_failed', (e as Error)?.message ?? String(e));
    }
    if (bytes.length > maxBytes) throw new Fallback('too_large', `${bytes.length} bytes > ${maxBytes}`);

    const got = createHash('sha256').update(bytes).digest('hex');
    if (got !== spec.sha256) throw new Fallback('sha256_mismatch', `the bytes hash to ${got}`);

    let ok = false;
    try {
      ok = verify(null, bundleMessage(spec.sha256, spec.version, spec.api), createPublicKey(key.ed25519_public_pem),
        Buffer.from(spec.signature, 'base64'));
    } catch (e) {
      throw new Fallback('bad_signature', (e as Error)?.message ?? String(e));
    }
    if (!ok) throw new Fallback('bad_signature', `not a signature of key ${spec.keyId}`);

    if (spec.api !== baked.JOIN_API_VERSION) {
      throw new Fallback('api_mismatch', `bundle api ${spec.api}, this bot is built for ${baked.JOIN_API_VERSION}`);
    }

    let mod: any;
    try {
      const pkgDir = bakedPackageDir();
      const filename = join(pkgDir, 'dist', `bundle-${spec.sha256.slice(0, 16)}.js`);
      const m = new Module(filename) as any;
      m.filename = filename;
      m.paths = (Module as any)._nodeModulePaths(pkgDir);
      m._compile(bytes.toString('utf8'), filename);
      mod = m.exports;
    } catch (e) {
      throw new Fallback('load_failed', (e as Error)?.message ?? String(e));
    }
    const missing = REQUIRED_EXPORTS.filter((k) => mod?.[k] === undefined);
    if (missing.length) throw new Fallback('missing_exports', missing.join(', '));
    if (mod.JOIN_API_VERSION !== spec.api) throw new Fallback('api_mismatch', `the bundle says api ${mod.JOIN_API_VERSION}`);
    if (mod.JOIN_BUNDLE_VERSION !== spec.version) throw new Fallback('version_mismatch', `the bundle says ${mod.JOIN_BUNDLE_VERSION}`);

    const report: JoinBundleReport = {
      source: 'bundle', version: spec.version, sha256: spec.sha256, key_id: spec.keyId, requested, load_ms: now() - started,
    };
    log(`[join-bundle] running bundle ${spec.version} (sha256 ${spec.sha256.slice(0, 12)}, key ${spec.keyId}, ${bytes.length} bytes, ${report.load_ms} ms)`);
    return { join: mod as JoinModule, report };
  } catch (e) {
    const why: JoinBundleFallback = e instanceof Fallback ? e.why : 'load_failed';
    const detail = ((e as Error)?.message ?? String(e)).slice(0, 300);
    log(`[join-bundle] FALLBACK to the baked join module: ${why} (${detail}); requested ${spec.version} sha256 ${String(spec.sha256).slice(0, 12)}`);
    return {
      join: baked,
      report: { source: 'baked', version: 'baked', requested, fallback: why, fallback_detail: detail, load_ms: now() - started },
    };
  }
}

/**
 * The deployment's knock settings from before join_policy, for a launch whose invocation carries no
 * policy: the runtime still forwards VEXA_GOOGLE_JOIN_MAX_KNOCKS / VEXA_GOOGLE_REKNOCK_BACKOFF_MS /
 * VEXA_GOOGLE_REKNOCK_WIPE into the pod. The bot turns them into a policy; the join module reads only
 * the policy (and checks its bounds).
 */
export function legacyJoinPolicyFromEnv(env: NodeJS.ProcessEnv = process.env): Record<string, unknown> | undefined {
  const g: Record<string, unknown> = {};
  const knocks = (env.VEXA_GOOGLE_JOIN_MAX_KNOCKS || '').trim();
  if (knocks) g.maxKnocks = Number(knocks);
  const backoff = (env.VEXA_GOOGLE_REKNOCK_BACKOFF_MS || '').trim();
  if (backoff) g.reknockBackoffMs = backoff.split(',').map((x) => Number(x.trim()));
  const wipe = (env.VEXA_GOOGLE_REKNOCK_WIPE || '').trim().toLowerCase();
  if (wipe) g.reknockWipe = wipe === '1' || wipe === 'true';
  return Object.keys(g).length ? { google_meet: g } : undefined;
}
