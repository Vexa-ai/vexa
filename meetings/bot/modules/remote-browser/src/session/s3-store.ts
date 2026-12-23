/**
 * The durable copy of a session in S3, moved with the `aws` command line.
 *
 * Restore is what a bot does, with a read-only key. Upload is what the operator's sign-in does,
 * with a key that can write. A bot never uploads: it sends its write-back to meeting-api.
 */
import { execFileSync } from 'child_process';
import { SessionSyncError } from './errors';
import { normalizeProfileDir } from './preferences';
import { BROWSER_DATA_DIR } from './profile-dir';
import { collectSessionProfile } from './profile-files';
import { SESSION_PROFILE, isCarriedProfilePath } from './profile';

/** Cache and lock paths of a full Chromium profile, for callers that sync a whole profile. Not used by the session store. */
export const BROWSER_CACHE_EXCLUDES = [
  "*/Cache/*", "*/Code Cache/*", "*/GrShaderCache/*", "*/ShaderCache/*", "*/GraphiteDawnCache/*",
  "*/Service Worker/*", "*BrowserMetrics*",
  "SingletonLock", "SingletonCookie", "SingletonSocket",
  "*/GPUCache/*", "*/DawnGraphiteCache/*", "*/DawnWebGPUCache/*",
  "*/blob_storage/*", "*/File System/*", "*/IndexedDB/*",
];

/** Where the store is and how to reach it. With path, endpoint or bucket missing, every function here does nothing. */
export interface S3Config {
  userdataS3Path?: string;
  s3Endpoint?: string;
  s3Bucket?: string;
  s3AccessKey?: string;
  s3SecretKey?: string;
}

/** Words for an `aws` failure: a missing command line tool is named as that; anything else carries the exit status. */
function describeAwsFailure(err: any): string {
  const status = err?.status ?? err?.code;
  if (status === 127 || err?.code === 'ENOENT') {
    return 'aws CLI not found on PATH — the bot image (or provisioning host) must ship it';
  }
  return `aws exited with ${String(status ?? 'unknown')}: ${String(err?.message ?? err)}`;
}

function getS3Env(config: S3Config): Record<string, string> {
  return {
    ...process.env as Record<string, string>,
    AWS_ACCESS_KEY_ID: config.s3AccessKey || '',
    AWS_SECRET_ACCESS_KEY: config.s3SecretKey || '',
    // The aws CLI needs a region. Without one it first asks the EC2 instance-metadata endpoint,
    // which takes ~12 s off AWS and outlasts the per-file upload timeout. S3-compatible stores
    // ignore the value; an operator's own AWS_DEFAULT_REGION (or AWS_REGION) still wins.
    AWS_DEFAULT_REGION: process.env.AWS_DEFAULT_REGION || 'us-east-1',
  };
}

/**
 * `aws s3 sync` between a folder and `s3://<bucket>/<s3Path>`, never following symlinks.
 * Excludes apply before includes, so `["*"]` plus a list moves exactly that list.
 * Arguments are passed as an array, never through a shell. Throws SessionSyncError for the direction's step.
 */
export function s3Sync(
  localDir: string, s3Path: string, config: S3Config, direction: 'up' | 'down',
  excludes: string[] = [], includes: string[] = [],
): void {
  if (!config.userdataS3Path || !config.s3Endpoint || !config.s3Bucket) return;
  const s3Uri = `s3://${config.s3Bucket}/${s3Path}`;
  const [src, dst] = direction === 'down' ? [`${s3Uri}/`, `${localDir}/`] : [`${localDir}/`, `${s3Uri}/`];
  console.log(`[s3-sync] S3 sync ${direction}: ${src} → ${dst}`);
  try {
    // argv-exec, never a shell — config values are arguments, they cannot inject.
    execFileSync(
      'aws',
      ['s3', 'sync', src, dst, '--endpoint-url', config.s3Endpoint, '--no-follow-symlinks',
        ...excludes.flatMap(e => ['--exclude', e]), ...includes.flatMap(i => ['--include', i])],
      { env: getS3Env(config), stdio: 'inherit', timeout: 300000 }
    );
  } catch (err: any) {
    // Attributed, typed failure naming the sync step + target (#724 C3). The pre-guard shape —
    // an unguarded exec — killed the process before Chromium launched with nothing on the
    // log naming the step (the #461 signature).
    throw new SessionSyncError(
      direction === 'down' ? 'session-restore' : 'session-save',
      `${describeAwsFailure(err)} (endpoint ${config.s3Endpoint}, path ${s3Path})`,
      err,
    );
  }
}

/** The objects stored under a prefix. Throws SessionSyncError("session-restore"). */
function listStoredSession(config: S3Config, prefix: string): Array<{ key: string; size: number }> {
  let text: string;
  try {
    text = execFileSync(
      'aws',
      ['s3api', 'list-objects-v2', '--bucket', config.s3Bucket!, '--prefix', prefix,
        '--endpoint-url', config.s3Endpoint!, '--output', 'json'],
      { env: getS3Env(config), encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'],
        timeout: 60000, maxBuffer: 32 * 1024 * 1024 },
    );
  } catch (err: any) {
    throw new SessionSyncError('session-restore',
      `${describeAwsFailure(err)} (endpoint ${config.s3Endpoint}, path ${prefix})`, err);
  }
  if (!text || !text.trim()) return [];
  let listing: any;
  try { listing = JSON.parse(text); } catch (err) {
    throw new SessionSyncError('session-restore',
      `the listing of ${prefix} is not JSON (endpoint ${config.s3Endpoint}, path ${prefix})`, err);
  }
  const contents = Array.isArray(listing?.Contents) ? listing.Contents : [];
  return contents
    .filter((o: any) => typeof o?.Key === 'string')
    .map((o: any) => ({ key: o.Key as string, size: Number(o.Size ?? 0) }));
}

/**
 * Restore the stored session into `dataDir`. The store is listed first and each key checked
 * against the profile; an object that is not a carried profile path, or is too large, is never
 * downloaded. Preferences is normalised after. Throws SessionSyncError("session-restore").
 */
export function syncBrowserDataFromS3(config: S3Config, dataDir: string = BROWSER_DATA_DIR): void {
  if (!config.userdataS3Path || !config.s3Endpoint || !config.s3Bucket) return;
  const base = `${config.userdataS3Path}/browser-data`;
  const wanted: string[] = [];
  let ignored = 0;
  for (const { key, size } of listStoredSession(config, `${base}/`)) {
    const rel = key.startsWith(`${base}/`) ? key.slice(base.length + 1) : '';
    if (isCarriedProfilePath(rel) && size <= SESSION_PROFILE.maxFileBytes) wanted.push(rel);
    else ignored++;
  }
  if (ignored) console.log(`[s3-sync] ${ignored} stored object(s) a session does not carry (outside the profile, or Session Storage) left in place, not restored`);
  if (!wanted.length) {
    console.log(`[s3-sync] no session profile stored at s3://${config.s3Bucket}/${base}/`);
    return;
  }
  wanted.sort();
  s3Sync(dataDir, base, config, 'down', ['*'], wanted);
  normalizeProfileDir(dataDir);
}

/**
 * Upload the session files of a live profile folder. Returns how many were sent; 0 means nothing
 * durable changed, which the sign-in treats as failure. A failed upload is logged, never thrown.
 */
export function syncBrowserDataToS3(config: S3Config, dataDir: string = BROWSER_DATA_DIR): number {
  if (!config.userdataS3Path || !config.s3Endpoint || !config.s3Bucket) return 0;
  const items = collectSessionProfile(dataDir);
  console.log(`[s3-sync] S3 save (session profile only, ${items.length} file(s)) from ${dataDir}...`);
  if (!items.length) return 0;
  try {
    s3Sync(dataDir, `${config.userdataS3Path}/browser-data`, config, 'up', ['*'], items.map((i) => i.path));
  } catch (err: any) {
    console.log(`[s3-sync] Warning: session upload failed: ${String(err?.message ?? err)}`);
    return 0;
  }
  console.log(`[s3-sync] Uploaded ${items.length} session profile file(s)`);
  return items.length;
}
