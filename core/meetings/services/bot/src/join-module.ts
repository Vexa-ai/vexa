/**
 * Which join module this bot runs: the copy of @vexa/join baked into its image, or a signed join
 * bundle meeting-api named in the invocation (`joinBundle`, invocation.v1). A bundle is the same
 * module built into one CommonJS file and published without an image build
 * (core/meetings/modules/join/scripts/join-bundle.mjs), so a join fix or an A/B arm reaches the
 * next bot in seconds.
 *
 * A bundle is executable code, so it runs only when every check passes, in this order:
 *   1. its URL starts with a prefix this image trusts (join-bundle-trust.json `url_prefixes`, plus
 *      the deployment's VEXA_JOIN_BUNDLE_URL_PREFIXES);
 *   2. the download completes within the time and size bounds;
 *   3. the bytes hash to the invocation's `sha256`;
 *   4. `sig` is an ed25519 signature over `vexa-join-bundle.v1\n<sha256>\n` by a key in the trust
 *      file (baked into the image; never taken from the invocation or the environment);
 *   5. it evaluates, and its JOIN_API_VERSION and exports match what this image's join driver calls.
 * Any failure runs the baked module and says why (`fallback_reason`). Nothing here throws.
 *
 * The report rides every lifecycle.v1 event as `join_bundle` (withJoinBundleReport), and meeting-api
 * stores it at `meeting.data.join_bundle`, so admission and failure rates compare per version.
 */
import { createHash, createPublicKey, verify } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname } from 'node:path';
import * as baked from '@vexa/join';
import type { LifecycleEvent } from './contracts.js';
import type { LifecycleSink } from './ports.js';

/** The module surface the bot calls. A bundle must export all of it. */
export type JoinModule = typeof baked;

/** The exports the join driver calls (join-driver.ts). A bundle missing one is refused. */
export const REQUIRED_EXPORTS = [
  'joinMeeting', 'AdmissionError',
  'leaveGoogleMeet', 'leaveMicrosoftTeams', 'leaveZoomMeeting', 'leaveJitsiMeeting',
  'startGoogleRemovalMonitor', 'startTeamsRemovalMonitor', 'startZoomRemovalMonitor', 'startJitsiRemovalMonitor',
  'stopZoomIncomingVideo',
] as const;

export const BAKED_VERSION = 'baked-in';

/** invocation.v1 `JoinBundle`. */
export interface JoinBundleRef {
  id: string;
  url: string;
  sha256: string;
  sig: string;
}

export type FallbackReason =
  | 'no_trusted_key' | 'url_not_allowed' | 'download' | 'too_large' | 'hash_mismatch' | 'bad_signature'
  | 'load_error' | 'interface_mismatch';

/** What ran, as lifecycle.v1 `join_bundle` and `meeting.data.join_bundle`. */
export interface JoinBundleReport {
  /** The bundle id that runs, or 'baked-in'. */
  version: string;
  source: 'bundle' | 'baked';
  /** The bundle the invocation asked for (absent when it asked for none). */
  requested?: string;
  fallback_reason?: FallbackReason;
  /** One line on the failure, for the operator (never the bundle's bytes or URL query). */
  detail?: string;
  /** The image this bot runs (VEXA_IMAGE_VERSION). */
  image?: string;
  /** The trusted key that verified the bundle. */
  key_id?: string;
  load_ms?: number;
}

export interface TrustFile {
  keys: Array<{ id: string; pem: string }>;
  url_prefixes: string[];
}

export function signedMessage(sha256: string): Buffer {
  return Buffer.from(`vexa-join-bundle.v1\n${sha256}\n`, 'utf8');
}

/** The id of the trusted key that verifies `sig` over `sha256`, or null. */
export function verifyBundleSignature(sha256: string, sig: string, keys: TrustFile['keys']): string | null {
  for (const k of keys) {
    try {
      if (verify(null, signedMessage(sha256), createPublicKey(k.pem), Buffer.from(sig, 'base64'))) return k.id;
    } catch { /* a malformed key or signature verifies nothing */ }
  }
  return null;
}

/** True when `url` is https (or a listed http prefix) under one of `prefixes`, compared after URL
 *  normalization so `..` segments and userinfo cannot step out of a prefix. */
export function urlAllowed(url: string, prefixes: readonly string[]): boolean {
  let u: URL;
  try { u = new URL(url); } catch { return false; }
  if (u.username || u.password) return false;
  const normalized = `${u.protocol}//${u.host}${u.pathname}`;
  return prefixes.some((p) => {
    try {
      const pu = new URL(p);
      return normalized.startsWith(`${pu.protocol}//${pu.host}${pu.pathname}`) && pu.pathname.endsWith('/');
    } catch { return false; }
  });
}

/** The trust file baked into the image beside this package (../join-bundle-trust.json). */
export function readTrustFile(path: string | URL = new URL('../join-bundle-trust.json', import.meta.url)): TrustFile {
  const raw = JSON.parse(readFileSync(path, 'utf8')) as Partial<TrustFile>;
  return { keys: raw.keys ?? [], url_prefixes: raw.url_prefixes ?? [] };
}

/** Evaluate CommonJS `source` with `require` resolving from `requireFrom` (the baked @vexa/join's
 *  own entry, so a bundle gets the image's playwright, never one of its own). */
export function evaluateCommonJs(source: string, requireFrom: string, filename: string): unknown {
  const req = createRequire(requireFrom);
  const module: { exports: unknown } = { exports: {} };
  // eslint-disable-next-line @typescript-eslint/no-implied-eval -- the verified bundle is CommonJS by design
  const fn = new Function('exports', 'require', 'module', '__filename', '__dirname', source);
  fn(module.exports, req, module, filename, dirname(filename));
  return module.exports;
}

/** The exports a bundle is missing or that differ in kind from the baked module's, or the API mismatch. */
export function interfaceProblem(mod: Record<string, unknown>, ref: JoinModule = baked): string | null {
  if (mod.JOIN_API_VERSION !== ref.JOIN_API_VERSION) {
    return `JOIN_API_VERSION ${String(mod.JOIN_API_VERSION)} ≠ image's ${ref.JOIN_API_VERSION}`;
  }
  const missing = REQUIRED_EXPORTS.filter((k) => typeof mod[k] !== 'function');
  return missing.length ? `missing exports: ${missing.join(', ')}` : null;
}

type FetchLike = (url: string, init: { signal: AbortSignal }) => Promise<{
  ok: boolean; status: number; headers: { get(name: string): string | null }; arrayBuffer(): Promise<ArrayBuffer>;
}>;

export interface LoadOptions {
  fetchImpl?: FetchLike;
  trust?: TrustFile;
  /** Prefixes the deployment adds (VEXA_JOIN_BUNDLE_URL_PREFIXES, comma-separated). */
  extraPrefixes?: string[];
  timeoutMs?: number;
  maxBytes?: number;
  imageVersion?: string;
  requireFrom?: string;
  now?: () => number;
  log?: (line: string) => void;
}

export interface LoadedJoinModule {
  mod: JoinModule;
  report: JoinBundleReport;
}

function bakedResult(image: string | undefined, requested?: string, reason?: FallbackReason, detail?: string): LoadedJoinModule {
  const report: JoinBundleReport = { version: BAKED_VERSION, source: 'baked' };
  if (requested) report.requested = requested;
  if (reason) report.fallback_reason = reason;
  if (detail) report.detail = detail.slice(0, 300);
  if (image) report.image = image;
  return { mod: baked, report };
}

/** Prefixes from VEXA_JOIN_BUNDLE_URL_PREFIXES. */
export function prefixesFromEnv(env: NodeJS.ProcessEnv): string[] {
  return (env.VEXA_JOIN_BUNDLE_URL_PREFIXES ?? '').split(',').map((s) => s.trim()).filter(Boolean);
}

/** The join module for this run. Never throws: every failure is the baked module plus a reason. */
export async function loadJoinModule(ref: JoinBundleRef | undefined, opts: LoadOptions = {}): Promise<LoadedJoinModule> {
  const image = opts.imageVersion;
  if (!ref) return bakedResult(image);
  const log = opts.log ?? ((l: string) => console.log(l));
  const now = opts.now ?? Date.now;
  const started = now();
  const fallback = (reason: FallbackReason, detail: string): LoadedJoinModule => {
    log(`[bot] join bundle ${ref.id}: ${reason} (${detail}) — running the baked-in join`);
    return bakedResult(image, ref.id, reason, detail);
  };
  let trust: TrustFile;
  try {
    trust = opts.trust ?? readTrustFile();
  } catch (e) {
    return fallback('no_trusted_key', `no trust file: ${String((e as Error)?.message ?? e)}`);
  }
  if (!trust.keys.length) return fallback('no_trusted_key', 'the image trusts no bundle key');
  const prefixes = [...trust.url_prefixes, ...(opts.extraPrefixes ?? [])];
  if (!urlAllowed(ref.url, prefixes)) {
    let where = '?';
    try { const u = new URL(ref.url); where = `${u.protocol}//${u.host}${u.pathname}`; } catch { /* unparseable */ }
    return fallback('url_not_allowed', `${where} is under no trusted prefix`);
  }
  const maxBytes = opts.maxBytes ?? 8 * 1024 * 1024;
  let bytes: Buffer;
  try {
    const fetchImpl = opts.fetchImpl ?? (globalThis.fetch as unknown as FetchLike);
    const res = await fetchImpl(ref.url, { signal: AbortSignal.timeout(opts.timeoutMs ?? 15_000) });
    if (!res.ok) return fallback('download', `HTTP ${res.status}`);
    const declared = Number(res.headers.get('content-length') ?? '0');
    if (declared > maxBytes) return fallback('too_large', `${declared} bytes > ${maxBytes}`);
    bytes = Buffer.from(await res.arrayBuffer());
  } catch (e) {
    return fallback('download', String((e as Error)?.message ?? e));
  }
  if (bytes.length > maxBytes) return fallback('too_large', `${bytes.length} bytes > ${maxBytes}`);
  const sha256 = createHash('sha256').update(bytes).digest('hex');
  if (sha256 !== ref.sha256) return fallback('hash_mismatch', `got ${sha256.slice(0, 16)}`);
  const keyId = verifyBundleSignature(sha256, ref.sig, trust.keys);
  if (!keyId) return fallback('bad_signature', `verifies under none of ${trust.keys.length} trusted key(s)`);
  let mod: Record<string, unknown>;
  try {
    const requireFrom = opts.requireFrom ?? createRequire(import.meta.url).resolve('@vexa/join');
    mod = evaluateCommonJs(bytes.toString('utf8'), requireFrom, `/join-bundle/${sha256}.js`) as Record<string, unknown>;
  } catch (e) {
    return fallback('load_error', String((e as Error)?.message ?? e));
  }
  const problem = interfaceProblem(mod);
  if (problem) return fallback('interface_mismatch', problem);
  const report: JoinBundleReport = { version: ref.id, source: 'bundle', requested: ref.id, key_id: keyId, load_ms: now() - started };
  if (image) report.image = image;
  log(`[bot] join bundle ${ref.id} loaded (key ${keyId}, ${bytes.length} bytes, ${report.load_ms} ms)`);
  return { mod: mod as unknown as JoinModule, report };
}

/**
 * The lifecycle sink with `join_bundle` on every event once the report is known. Additive on
 * lifecycle.v1 (additionalProperties: true), like `join_evidence`; meeting-api persists it at
 * `meeting.data.join_bundle`.
 */
export function withJoinBundleReport(sink: LifecycleSink, report: () => JoinBundleReport | undefined): LifecycleSink {
  const tag = (e: LifecycleEvent): LifecycleEvent => {
    const r = report();
    return r ? { ...e, join_bundle: r } : e;
  };
  const out: LifecycleSink = { emit: (e) => sink.emit(tag(e)) };
  if (sink.emitReachable) {
    const reach = sink.emitReachable.bind(sink);
    out.emitReachable = (e) => reach(tag(e));
  }
  return out;
}
