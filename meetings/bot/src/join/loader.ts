/**
 * Which @vexa/join this launch runs: the signed bundle its hot configuration names (signed-bundle.ts), or
 * the module baked into the image. A bundle must also evaluate, export every function the bot calls and
 * report the version it was named.
 *
 * Loaded with the baked package's own resolution paths, so the bundle's `playwright` is the image's.
 */
import Module, { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import * as baked from '@vexa/join';
import type { HotBundleSpec } from '../hot/env.js';
import { Fallback, loadBundle, type BundleReport, type LoadOptions } from '../hot/signed-bundle.js';

export type JoinModule = typeof baked;

/** What the bot needs from a join module; a bundle missing any of these is not used. */
export const REQUIRED_EXPORTS = [
  'joinMeeting', 'AdmissionError',
  'leaveGoogleMeet', 'leaveMicrosoftTeams', 'leaveZoomMeeting', 'leaveJitsiMeeting',
  'startGoogleRemovalMonitor', 'startTeamsRemovalMonitor', 'startZoomRemovalMonitor', 'startJitsiRemovalMonitor',
  'stopZoomIncomingVideo', 'JOIN_API_VERSION', 'JOIN_BUNDLE_VERSION',
] as const;

/** What a platform newer than those needs. A bundle signed before it is still good for every other
 *  platform; for this one the image's own module joins. */
const PLATFORM_EXPORTS: Record<string, readonly (keyof JoinModule)[]> = {
  nextcloud_talk: ['leaveNextcloudTalkMeeting', 'startNextcloudTalkRemovalMonitor'],
  telemost: ['leaveTelemostMeeting', 'startTelemostRemovalMonitor'],
};

export function joinModuleFor(platform: string, join: JoinModule): JoinModule {
  return (PLATFORM_EXPORTS[platform] ?? []).every((k) => join[k] !== undefined) ? join : baked;
}

/** The directory node resolves the baked @vexa/join's own dependencies from. */
function bakedPackageDir(): string {
  const req = createRequire(import.meta.url);
  return dirname(dirname(req.resolve('@vexa/join')));   // …/join/dist/index.js → …/join
}

function evaluate(bytes: Buffer, spec: HotBundleSpec): JoinModule {
  const pkgDir = bakedPackageDir();
  const filename = join(pkgDir, 'dist', `bundle-${spec.sha256.slice(0, 16)}.js`);
  const m = new Module(filename) as any;
  m.filename = filename;
  m.paths = (Module as any)._nodeModulePaths(pkgDir);
  m._compile(bytes.toString('utf8'), filename);
  const mod = m.exports;
  const missing = REQUIRED_EXPORTS.filter((k) => mod?.[k] === undefined);
  if (missing.length) throw new Fallback('missing_exports', missing.join(', '));
  if (mod.JOIN_API_VERSION !== spec.api) throw new Fallback('api_mismatch', `the bundle says api ${mod.JOIN_API_VERSION}`);
  if (mod.JOIN_BUNDLE_VERSION !== spec.version) throw new Fallback('version_mismatch', `the bundle says ${mod.JOIN_BUNDLE_VERSION}`);
  return mod as JoinModule;
}

export async function loadJoinModule(spec: HotBundleSpec | undefined, opts: LoadOptions = {}): Promise<{ join: JoinModule; report: BundleReport }> {
  const { value, report } = await loadBundle('join', spec, baked.JOIN_API_VERSION, baked, evaluate, opts);
  return { join: value, report };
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

/** `hot` over `base`, field by field: a hot policy that names one number leaves the deployment's others. */
export function withHotPolicy(
  base: Record<string, unknown> | undefined, hot: Record<string, Record<string, unknown>> | undefined,
): Record<string, unknown> | undefined {
  if (!hot) return base;
  const out: Record<string, unknown> = { ...base };
  for (const [platform, fields] of Object.entries(hot)) out[platform] = { ...(out[platform] as object | undefined), ...fields };
  return out;
}
