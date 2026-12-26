/** What crosses to the S3 store and back: profile files only, failures named, a region on every call. */
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'fs';
import { join } from 'path';
import { SessionSyncError } from '../errors';
import { SESSION_PROFILE } from '../profile';
import { collectSessionProfile } from '../profile-files';
import { syncBrowserDataFromS3, syncBrowserDataToS3 } from '../s3-store';
import { base, calls, config, flagValues, installFakeAws, listingFile, realPath, regionFile, resetLog, withFakePath } from './fake-aws';
import { check, isClean, makeLiveProfile, oldPrefs, oldSet, tempDir, finish } from './support';

// ── restore pulls only the profile, even when other keys are stored ──────
const stored = [
  ['Local State', 10], ['Default/Cookies', 100], ['Default/Preferences', 50],
  ['Default/Local Storage/leveldb/CURRENT', 16], ['Default/Local Storage/leveldb/000003.log', 200],
  ['Default/Session Storage/MANIFEST-000001', 30],
  // stored under the prefix, never part of a session:
  ['Default/Extensions/evil/1.0/manifest.json', 10], ['Default/Cache/data_0', 10],
  ['Default/Local Storage/leveldb/LOCK', 0], ['Default/Local Storage/../../planted', 10],
  ['Default/Session Storage/nested/000001.log', 10], ['Default/Web Data', SESSION_PROFILE.maxFileBytes + 1],
  ['Default/Bookmarks', 10],
] as const;
// Session Storage is a contract path (an older copy may hold it) but no restore carries it any more.
const allowedStored = ['Default/Cookies', 'Default/Local Storage/leveldb/000003.log', 'Default/Local Storage/leveldb/CURRENT',
  'Default/Preferences', 'Local State'];
writeFileSync(listingFile, JSON.stringify({
  Contents: [
    ...stored.map(([k, size]) => ({ Key: `${base}/${k}`, Size: size })),
    { Key: 'userdata/test-identity/browser-data-other/Cookies', Size: 1 },   // a sibling prefix
  ],
}));
installFakeAws('ok');
process.env.PATH = withFakePath;
resetLog();
const restoreDir = tempDir();
syncBrowserDataFromS3(config, restoreDir);
const restoreCalls = calls();
check(restoreCalls.length === 2, `restore: expected a listing + one download, got ${restoreCalls.length} aws call(s)`);
const [listCall, syncCall] = restoreCalls;
check(listCall?.[0] === 's3api' && listCall?.[1] === 'list-objects-v2', 'restore lists the stored prefix first');
check(flagValues(listCall ?? [], '--prefix')[0] === `${base}/`, 'the listing is limited to the session prefix');
check(syncCall?.[0] === 's3' && syncCall?.[1] === 'sync', 'restore downloads with one sync');
check(syncCall?.[2] === `s3://vexa-test/${base}/` && syncCall?.[3] === `${restoreDir}/`, 'restore downloads the prefix into the bot dir');
const excludes = flagValues(syncCall ?? [], '--exclude');
const includes = flagValues(syncCall ?? [], '--include');
check(excludes.length === 1 && excludes[0] === '*', 'restore excludes everything, then includes profile paths');
check((syncCall ?? []).indexOf('--exclude') < (syncCall ?? []).indexOf('--include'), 'the exclude-all filter precedes the includes');
check(JSON.stringify([...includes].sort()) === JSON.stringify([...allowedStored].sort()),
  `restore includes exactly the stored profile paths, got ${JSON.stringify(includes)}`);
for (const planted of ['Extensions', 'Cache', 'LOCK', 'planted', 'nested', 'Web Data', 'Bookmarks', 'browser-data-other', 'Session Storage']) {
  check(!(syncCall ?? []).some((a) => a.includes(planted)), `restore must never name '${planted}'`);
}

// ── nothing stored that belongs to a session → no download at all ──────
writeFileSync(listingFile, JSON.stringify({ Contents: [{ Key: `${base}/Default/Extensions/x/manifest.json`, Size: 1 }] }));
resetLog();
syncBrowserDataFromS3(config, restoreDir);
check(calls().length === 1, 'restore with no profile path stored makes no download call');
writeFileSync(listingFile, '');
resetLog();
let emptyThrew = false;
try { syncBrowserDataFromS3(config, restoreDir); } catch { emptyThrew = true; }
check(!emptyThrew && calls().length === 1, 'an empty listing is an empty session, not a failure');
rmSync(listingFile, { force: true });

// ── upload sends only the profile, regular files only ───────────────────────
const liveDir = makeLiveProfile();
const collected = collectSessionProfile(liveDir).map((f) => f.path);
resetLog();
const uploaded = syncBrowserDataToS3(config, liveDir);
check(uploaded === 3, `upload should send the 3 profile files present, got ${uploaded}`);
const upCalls = calls();
check(upCalls.length === 1, `upload: expected one aws sync, got ${upCalls.length}`);
const up = upCalls[0] ?? [];
check(up[2] === `${liveDir}/` && up[3] === `s3://vexa-test/${base}/`, 'upload reads the LIVE dataDir handed in and targets the prefix');
check(up.includes('--no-follow-symlinks'), 'upload never follows a symlink');
check(JSON.stringify(flagValues(up, '--include')) === JSON.stringify(collected), 'upload includes exactly the collected files');
for (const planted of ['Extensions', 'Cache', 'LOCK', 'Web Data', 'Session Storage']) {
  check(!up.some((a) => a.includes(planted)), `upload must never name '${planted}'`);
}

// ── incomplete config is a no-op (guest/anonymous path untouched) ───────
resetLog();
const noop = syncBrowserDataToS3({ userdataS3Path: 'x' }, liveDir);   // no endpoint/bucket
check(noop === 0 && calls().length === 0, 'incomplete S3 config must be a no-op (0 uploads, no aws calls)');

// ── upload failures are warnings, never throws (teardown safety) ─────────
installFakeAws('fail');
resetLog();
let threw = false;
let count = -1;
try { count = syncBrowserDataToS3(config, liveDir); } catch { threw = true; }
check(!threw, 'upload must NEVER throw on failure');
check(count === 0, `a failing upload must report 0 files, got ${count}`);

// ── restore failure is a typed, attributed SessionSyncError ───
let restoreErr: unknown;
try { syncBrowserDataFromS3(config, liveDir); } catch (e) { restoreErr = e; }
check(restoreErr instanceof SessionSyncError, 'failing restore must throw SessionSyncError (typed, not a bare exec death)');
if (restoreErr instanceof SessionSyncError) {
  check(restoreErr.step === 'session-restore', `restore error must name the session-restore step, got '${restoreErr.step}'`);
  const namedEndpoint = /\(endpoint (.+?), path /.exec(restoreErr.message)?.[1];
  check(namedEndpoint === config.s3Endpoint, `restore error must name the exact endpoint, got '${namedEndpoint}'`);
}

// ── a missing aws CLI is named as such ──────────────────────────────────
process.env.PATH = join(tempDir(), 'empty-bin');   // no aws anywhere on PATH
mkdirSync(process.env.PATH, { recursive: true });
let missingErr: unknown;
try { syncBrowserDataFromS3(config, liveDir); } catch (e) { missingErr = e; }
check(missingErr instanceof SessionSyncError, 'missing aws CLI must still surface as SessionSyncError');
check(String((missingErr as Error)?.message ?? '').includes('aws CLI not found'), 'missing aws CLI must be named in the error');
process.env.PATH = realPath;

// ── restore with incomplete config is a no-op (anonymous bots unaffected) ──
let noopThrew = false;
try { syncBrowserDataFromS3({}, liveDir); } catch { noopThrew = true; }
check(!noopThrew, 'restore with no S3 config must be a no-op');

// the S3 restore of an old stored copy leaves Session Storage in the store and cleans Preferences
installFakeAws('ok');
process.env.PATH = withFakePath;
writeFileSync(listingFile, JSON.stringify({ Contents: oldSet.map((f) => ({ Key: `${base}/${f.path}`, Size: f.data.length })) }));
resetLog();
const s3Old = tempDir();
mkdirSync(join(s3Old, 'Default'), { recursive: true });
writeFileSync(join(s3Old, 'Default', 'Preferences'), JSON.stringify(oldPrefs));   // what the fake sync "downloaded"
syncBrowserDataFromS3(config, s3Old);
const s3Includes = flagValues(calls()[1] ?? [], '--include');
check(s3Includes.length === 3 && !s3Includes.some((i) => i.includes('Session Storage')), `S3 restore never downloads Session Storage, got ${JSON.stringify(s3Includes)}`);
isClean(readFileSync(join(s3Old, 'Default', 'Preferences')), 'S3 restore');
process.env.PATH = realPath;
rmSync(listingFile, { force: true });

// ── every aws call carries a region ──────────────────────────────────────
const regions = (): string[] => (existsSync(regionFile) ? readFileSync(regionFile, 'utf8').split('\n').filter((l) => l) : []);
const operatorRegion = process.env.AWS_DEFAULT_REGION;
installFakeAws('ok');
process.env.PATH = withFakePath;
for (const [set, expected] of [[undefined, 'us-east-1'], ['eu-west-2', 'eu-west-2']] as const) {
  if (set === undefined) delete process.env.AWS_DEFAULT_REGION; else process.env.AWS_DEFAULT_REGION = set;
  rmSync(regionFile, { force: true });
  const regionDir = tempDir();
  syncBrowserDataFromS3(config, regionDir);
  mkdirSync(join(regionDir, 'Default'), { recursive: true });
  writeFileSync(join(regionDir, 'Default', 'Cookies'), 'c');
  syncBrowserDataToS3(config, regionDir);
  const seen = regions();
  check(seen.length >= 2, `region: expected at least a listing and an upload, got ${seen.length} aws call(s)`);
  check(seen.every((r) => r === expected),
    `region: every aws call must run with AWS_DEFAULT_REGION=${expected}, got ${JSON.stringify(seen)}`);
}
if (operatorRegion === undefined) delete process.env.AWS_DEFAULT_REGION; else process.env.AWS_DEFAULT_REGION = operatorRegion;
process.env.PATH = realPath;

finish('session s3-store');
