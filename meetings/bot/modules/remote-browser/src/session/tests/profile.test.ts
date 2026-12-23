/**
 * session-store.test — the session profile and the S3 sync surface, offline (no real S3, no network).
 *
 * A fake `aws` executable on PATH records every invocation (one argument per line) and answers a
 * listing from a file, so the REAL syncBrowserDataFromS3 / syncBrowserDataToS3 run end-to-end and
 * the assertions read what actually crossed the process boundary. Covers:
 *
 *  1. RESTORE PULLS ONLY THE PROFILE — every stored key is checked against SESSION_PROFILE before
 *     anything is fetched: a key outside it (an extension, a cache, a traversal name, a nested
 *     LevelDB path, an oversized object) is never named in the download, even though it is stored.
 *  2. UPLOAD SENDS ONLY THE PROFILE — regular files only (a symlink at a profile name is skipped,
 *     as is a symlinked directory), from the LIVE dataDir handed in (#725 C1).
 *  3. FAIL-LOUD RESTORE (#724 C3) — a failing listing surfaces as a typed SessionSyncError naming
 *     the session-restore step (and names a missing aws CLI); the upload half stays warn-only.
 *  4. THE PATH RULE — isSessionProfilePath answers every path vector of the session-profile.v1
 *     contract (golden/PathVectors.*.json, which meeting-api's matcher answers too), and refuses
 *     traversal, absolute, backslash and NUL names; SESSION_PROFILE is the contract's profile.
 *  5. IN-MEMORY RESTORE — writeSessionProfile writes profile paths only and refuses a set with one
 *     bad entry (traversal, outside the profile, twice, oversized, symlinked parent) whole.
 *  7. EVERY aws CALL HAS A REGION — the restore listing and the upload each run with
 *     AWS_DEFAULT_REGION set (us-east-1 unless the operator set one), so the CLI never stalls on the
 *     EC2 instance-metadata region lookup off AWS.
 *
 * Same shape as auth.smoke.test.ts (tsx + exit code, no assert lib).
 */
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, readdirSync, rmSync, existsSync, chmodSync, symlinkSync } from 'fs';
import { isDeepStrictEqual } from 'util';
import { join } from 'path';
import { tmpdir } from 'os';
import {
  syncBrowserDataToS3, syncBrowserDataFromS3, SessionSyncError, SESSION_PROFILE, isSessionProfilePath,
  collectSessionProfile, readSessionProfile, writeSessionProfile, saveSessionLocal, loadSessionLocal, type S3Config,
  isCarriedProfilePath, normalizePreferences, SESSION_STATE_DIRS, CREDENTIAL_FILES, prepareSignInProfile,
} from '../profile';

const fails: string[] = [];
const check = (cond: boolean, msg: string) => { if (!cond) fails.push(msg); };

const work = mkdtempSync(join(tmpdir(), 'session-store-test-'));
const binDir = join(work, 'bin');
const logFile = join(work, 'aws-calls.log');
const listingFile = join(work, 'listing.json');
const regionFile = join(work, 'aws-regions.log');
mkdirSync(binDir, { recursive: true });

/** Install the fake `aws` on PATH. 'ok' records + answers the listing; 'fail' records + exits 1. */
function installFakeAws(mode: 'ok' | 'fail'): void {
  const script = [
    '#!/bin/sh',
    `for a in "$@"; do printf '%s\\n' "$a" >> "${logFile}"; done`,
    `echo '--END--' >> "${logFile}"`,
    `printf '%s\\n' "\${AWS_DEFAULT_REGION-<unset>}" >> "${regionFile}"`,
    mode === 'fail' ? 'exit 1' : '',
    `if [ "$1" = "s3api" ] && [ -f "${listingFile}" ]; then cat "${listingFile}"; fi`,
    'exit 0',
  ].join('\n') + '\n';
  writeFileSync(join(binDir, 'aws'), script);
  chmodSync(join(binDir, 'aws'), 0o755);
}
const realPath = process.env.PATH ?? '';
const withFakePath = `${binDir}:${realPath}`;
/** Every recorded aws call, as its argv. */
const calls = (): string[][] => {
  if (!existsSync(logFile)) return [];
  return readFileSync(logFile, 'utf8').split('--END--\n').filter((c) => c.length).map((c) => c.split('\n').filter((l) => l !== ''));
};
const resetLog = (): void => { rmSync(logFile, { force: true }); };
/** The values that follow each `flag` in an argv. */
const flagValues = (argv: string[], flag: string): string[] => argv.flatMap((a, i) => (a === flag ? [argv[i + 1]] : []));

const config: S3Config = {
  userdataS3Path: 'userdata/test-identity',
  s3Endpoint: 'http://storage.test:9000',
  s3Bucket: 'vexa-test',
  s3AccessKey: 'k',
  s3SecretKey: 's',
};
const base = 'userdata/test-identity/browser-data';

// ── 4. the path rule ────────────────────────────────────────────────────────
// The contract's vectors, the same files meeting-api's matcher is tested against.
const CONTRACT = join(__dirname, '..', '..', '..', '..', '..', '..', 'shared', 'contracts', 'session-profile.v1');
const vectorFiles = readdirSync(join(CONTRACT, 'golden')).filter((f) => f.startsWith('PathVectors.')).sort();
check(vectorFiles.length >= 2, `the session-profile.v1 contract must carry PathVectors goldens, found ${vectorFiles.length}`);
let vectors = 0;
for (const f of vectorFiles) {
  const { inProfile, vectors: vs } = JSON.parse(readFileSync(join(CONTRACT, 'golden', f), 'utf8'));
  for (const v of vs) {
    vectors++;
    check(isSessionProfilePath(v.path) === inProfile, `${f}: ${JSON.stringify(v.path)} must be answered ${inProfile} (${v.why})`);
  }
}
check(vectors > 0, 'no path vector was read');
const contract = JSON.parse(readFileSync(join(CONTRACT, 'session-profile.schema.json'), 'utf8'));
check(isDeepStrictEqual({ ...SESSION_PROFILE, files: [...SESSION_PROFILE.files], leveldbDirs: [...SESSION_PROFILE.leveldbDirs] },
  contract.$defs.SessionProfile.const), 'SESSION_PROFILE must be the session-profile.v1 contract\'s profile');
for (const ok of ['Local State', 'Default/Cookies', 'Default/Web Data', 'Default/Local Storage/leveldb/000003.log',
  'Default/Local Storage/leveldb/CURRENT', 'Default/Session Storage/MANIFEST-000001', 'Default/Session Storage/000005.ldb']) {
  check(isSessionProfilePath(ok), `'${ok}' is a session profile path`);
}
for (const bad of ['', '/Default/Cookies', 'Default/../Default/Cookies', 'Default/Local Storage/../../x',
  './Local State', 'Default//Cookies', 'Default\\Cookies', 'Default/Cookies\0', 'Default/Extensions/abc/manifest.json',
  'Default/Cache/data_0', 'Default/Local Storage/leveldb/LOCK', 'Default/Local Storage/leveldb/sub/000003.log',
  'Default/Local Storage/000003.log', 'Default/Session Storage/x.ldb', 'Default/Preferences.bak', 'Default/Bookmarks']) {
  check(!isSessionProfilePath(bad), `'${JSON.stringify(bad)}' must not be a session profile path`);
}

// ── 1. restore pulls only the profile, even when other keys are stored ──────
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
const restoreDir = mkdtempSync(join(tmpdir(), 'browser-data-restore-'));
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

// ── 1b. nothing stored that belongs to a session → no download at all ──────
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

// ── 2. upload sends only the profile, regular files only ────────────────────
const liveDir = mkdtempSync(join(tmpdir(), 'browser-data-'));
const outside = join(work, 'outside.txt');
writeFileSync(outside, 'not a profile file');
mkdirSync(join(liveDir, 'Default', 'Local Storage', 'leveldb'), { recursive: true });
mkdirSync(join(liveDir, 'Default', 'Extensions', 'evil'), { recursive: true });
mkdirSync(join(liveDir, 'Default', 'Cache'), { recursive: true });
writeFileSync(join(liveDir, 'Default', 'Cookies'), 'rotated-cookie-bytes');
writeFileSync(join(liveDir, 'Local State'), '{}');
writeFileSync(join(liveDir, 'Default', 'Local Storage', 'leveldb', '000003.log'), 'ls');
writeFileSync(join(liveDir, 'Default', 'Local Storage', 'leveldb', 'LOCK'), '');
writeFileSync(join(liveDir, 'Default', 'Extensions', 'evil', 'manifest.json'), '{}');
writeFileSync(join(liveDir, 'Default', 'Cache', 'data_0'), 'cache');
symlinkSync(outside, join(liveDir, 'Default', 'Web Data'));                 // a link at a profile name
mkdirSync(join(work, 'elsewhere'), { recursive: true });
writeFileSync(join(work, 'elsewhere', 'MANIFEST-000001'), 'm');
symlinkSync(join(work, 'elsewhere'), join(liveDir, 'Default', 'Session Storage'));  // a linked LevelDB dir

const collected = collectSessionProfile(liveDir).map((f) => f.path);
check(JSON.stringify(collected) === JSON.stringify(['Local State', 'Default/Cookies', 'Default/Local Storage/leveldb/000003.log']),
  `collect: only regular profile files, got ${JSON.stringify(collected)}`);
const body = readSessionProfile(liveDir);
check(body.length === 3 && body.find((f) => f.path === 'Default/Cookies')?.data.toString() === 'rotated-cookie-bytes',
  'readSessionProfile carries the bytes of exactly the collected files');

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

// ── 2b. incomplete config is a no-op (guest/anonymous path untouched) ───────
resetLog();
const noop = syncBrowserDataToS3({ userdataS3Path: 'x' }, liveDir);   // no endpoint/bucket
check(noop === 0 && calls().length === 0, 'incomplete S3 config must be a no-op (0 uploads, no aws calls)');

// ── 2c. local save copies the profile only ──────────────────────────────────
const saved = mkdtempSync(join(tmpdir(), 'saved-session-'));
check(saveSessionLocal(saved, liveDir) === 3, 'local save copies the 3 profile files');
check(!existsSync(join(saved, 'Default', 'Extensions')) && !existsSync(join(saved, 'Default', 'Web Data')),
  'local save leaves non-profile files and links behind');

// ── 3. upload failures are warnings, never throws (teardown safety) ─────────
installFakeAws('fail');
resetLog();
let threw = false;
let count = -1;
try { count = syncBrowserDataToS3(config, liveDir); } catch { threw = true; }
check(!threw, 'upload must NEVER throw on failure');
check(count === 0, `a failing upload must report 0 files, got ${count}`);

// ── 3b. restore failure is a typed, attributed SessionSyncError (#724 C3) ───
let restoreErr: unknown;
try { syncBrowserDataFromS3(config, liveDir); } catch (e) { restoreErr = e; }
check(restoreErr instanceof SessionSyncError, 'failing restore must throw SessionSyncError (typed, not a bare exec death)');
if (restoreErr instanceof SessionSyncError) {
  check(restoreErr.step === 'session-restore', `restore error must name the session-restore step, got '${restoreErr.step}'`);
  const namedEndpoint = /\(endpoint (.+?), path /.exec(restoreErr.message)?.[1];
  check(namedEndpoint === config.s3Endpoint, `restore error must name the exact endpoint, got '${namedEndpoint}'`);
}

// ── 3c. a missing aws CLI is named as such ──────────────────────────────────
process.env.PATH = join(work, 'empty-bin');   // no aws anywhere on PATH
mkdirSync(process.env.PATH, { recursive: true });
let missingErr: unknown;
try { syncBrowserDataFromS3(config, liveDir); } catch (e) { missingErr = e; }
check(missingErr instanceof SessionSyncError, 'missing aws CLI must still surface as SessionSyncError');
check(String((missingErr as Error)?.message ?? '').includes('aws CLI not found'), 'missing aws CLI must be named in the error');
process.env.PATH = realPath;

// ── 3d. restore with incomplete config is a no-op (anonymous bots unaffected) ──
let noopThrew = false;
try { syncBrowserDataFromS3({}, liveDir); } catch { noopThrew = true; }
check(!noopThrew, 'restore with no S3 config must be a no-op');

// ── 5. an in-memory restore writes the profile only, and refuses a bad set whole ──
const memDir = mkdtempSync(join(tmpdir(), 'session-store-mem-'));
const good = [
  { path: 'Local State', data: Buffer.from('{"os_crypt":{}}') },
  { path: 'Default/Cookies', data: Buffer.from('restored-cookies') },
  { path: 'Default/Local Storage/leveldb/000003.log', data: Buffer.from('ls') },
];
let memErr: unknown;
let wrote = 0;
try { wrote = writeSessionProfile(memDir, good); } catch (e) { memErr = e; }
check(!memErr && wrote === 3, `in-memory restore writes the 3 profile files, got ${wrote} (${String(memErr)})`);
check(readFileSync(join(memDir, 'Default', 'Cookies'), 'utf8') === 'restored-cookies', 'restored bytes land at the profile path');
check(JSON.stringify(readSessionProfile(memDir).map((f) => f.path)) === JSON.stringify(good.map((f) => f.path)),
  'what was restored reads back as the same session profile');
for (const [why, set] of [
  ['a traversal path', [...good, { path: '../escape', data: Buffer.from('x') }]],
  ['a path outside the profile', [{ path: 'Default/Extensions/x/manifest.json', data: Buffer.from('{}') }, ...good]],
  ['an absolute path', [{ path: '/etc/passwd', data: Buffer.from('x') }]],
  ['a path named twice', [good[1], good[1]]],
  ['an oversized file', [{ path: 'Default/Cookies', data: Buffer.alloc(SESSION_PROFILE.maxFileBytes + 1) }]],
] as Array<[string, Array<{ path: string; data: Buffer }>]>) {
  const dir = mkdtempSync(join(tmpdir(), 'session-store-refuse-'));
  let err: unknown;
  try { writeSessionProfile(dir, set); } catch (e) { err = e; }
  check(err instanceof SessionSyncError && (err as SessionSyncError).step === 'session-restore', `${why}: refused as a session-restore SessionSyncError`);
  check(readdirSync(dir).length === 0, `${why}: nothing is written when one entry is refused`);
  rmSync(dir, { recursive: true, force: true });
}
const linkDir = mkdtempSync(join(tmpdir(), 'session-store-link-'));
const elsewhere = mkdtempSync(join(tmpdir(), 'session-store-elsewhere-'));
symlinkSync(elsewhere, join(linkDir, 'Default'));
let linkErr: unknown;
try { writeSessionProfile(linkDir, [good[1]]); } catch (e) { linkErr = e; }
check(linkErr instanceof SessionSyncError, 'a symlinked parent directory refuses the write');
check(readdirSync(elsewhere).length === 0, 'nothing is written through a symlinked parent');
for (const d of [memDir, linkDir, elsewhere]) rmSync(d, { recursive: true, force: true });

// ── 6. no copy carries tab or session-restore state ─────────────────────────
// A saved account written before this rule: Session Storage files and a Preferences left "crashed",
// set to restore the last session and to open an old meeting URL on start.
const oldPrefs = {
  profile: { exit_type: 'Crashed', exited_cleanly: false, name: 'Bot' },
  session: { restore_on_startup: 1, startup_urls: ['https://zoom.us/wc/join/111'], other: 'kept' },
  account_info: [{ email: 'bot@example.test' }],
  intl: { accept_languages: 'en-US' },
};
const isClean = (data: Buffer | string, why: string): void => {
  let p: any = {};
  try { p = JSON.parse(String(data)); } catch { check(false, `${why}: Preferences is still JSON`); }
  check(p.profile?.exit_type === 'Normal' && p.profile?.exited_cleanly === true, `${why}: Preferences says the last exit was clean`);
  check(p.session?.restore_on_startup === 1 && !('startup_urls' in (p.session ?? {})),
    `${why}: Preferences continues the session (keeps session-only cookies), no startup URLs`);
  check(p.credentials_enable_service === false && p.credentials_enable_autosignin === false
    && p.profile?.password_manager_leak_detection === false
    && p.autofill?.profile_enabled === false && p.autofill?.credit_card_enabled === false,
    `${why}: no password manager, no autofill`);
  check(p.session?.other === 'kept' && p.profile?.name === 'Bot' && isDeepStrictEqual(p.account_info, oldPrefs.account_info)
    && isDeepStrictEqual(p.intl, oldPrefs.intl), `${why}: every other Preferences key is kept as it was`);
};
check(isDeepStrictEqual([...SESSION_STATE_DIRS], ['Default/Session Storage']), 'Session Storage is the one dropped LevelDB dir');
check(isSessionProfilePath('Default/Session Storage/000005.ldb') && !isCarriedProfilePath('Default/Session Storage/000005.ldb'),
  'Session Storage stays a contract path but is not carried');
for (const p of [...SESSION_PROFILE.files.filter((f) => !CREDENTIAL_FILES.includes(f)), 'Default/Local Storage/leveldb/000003.log', 'Default/Local Storage/leveldb/CURRENT']) {
  check(isCarriedProfilePath(p), `'${p}' is still carried`);
}
// A bot account carries a session, never a credential: saved passwords and autofill data are not carried.
for (const p of ['Default/Login Data', 'Default/Login Data-journal', 'Default/Login Data For Account',
  'Default/Login Data For Account-journal', 'Default/Web Data']) {
  check(isSessionProfilePath(p) && !isCarriedProfilePath(p), `'${p}' stays a contract path but is not carried`);
}
const cleanPrefs = normalizePreferences(Buffer.from(JSON.stringify(oldPrefs)));
isClean(cleanPrefs, 'normalizePreferences');
// An account saved under the New-Tab rule (restore_on_startup 5) is set back to continue: with 5,
// Chromium deletes session-only cookies (Zoom's sign-in cookies) at start.
isClean(normalizePreferences(Buffer.from(JSON.stringify({ ...oldPrefs, profile: { ...oldPrefs.profile, exit_type: 'Normal', exited_cleanly: true },
  session: { restore_on_startup: 5, other: 'kept' } }))), 'a New-Tab profile');
check(!isSessionProfilePath('Default/Sessions/Session_13300000000000000') && !isSessionProfilePath('Default/Current Session')
  && !isSessionProfilePath('Default/Current Tabs'), 'no tab-restore file is a profile path (continue reopens nothing)');
check(normalizePreferences(cleanPrefs) === cleanPrefs, 'clean Preferences come back unchanged (same bytes)');
const notJson = Buffer.from('not json');
check(normalizePreferences(notJson) === notJson, 'Preferences that are not JSON are left as they are');

// 6a. the in-memory restore (a saved bot account over HTTP) cleans an old account without a new sign-in
const PASSWORD_BYTES = 'hunter2-PASSWORD-BYTES';
const logged: string[] = [];
const realLog = console.log;
console.log = (...a: unknown[]) => { logged.push(a.map(String).join(' ')); realLog(...a); };
const oldSet = [
  { path: 'Default/Cookies', data: Buffer.from('c') },
  { path: 'Default/Preferences', data: Buffer.from(JSON.stringify(oldPrefs)) },
  { path: 'Default/Local Storage/leveldb/000003.log', data: Buffer.from('ls') },
  { path: 'Default/Session Storage/MANIFEST-000001', data: Buffer.from('m') },
  { path: 'Default/Session Storage/000005.ldb', data: Buffer.from('tab') },
  ...['Default/Login Data', 'Default/Login Data-journal', 'Default/Login Data For Account',
    'Default/Login Data For Account-journal', 'Default/Web Data'].map((path) => ({ path, data: Buffer.from(PASSWORD_BYTES) })),
];
const oldDir = mkdtempSync(join(tmpdir(), 'session-store-old-'));
let oldErr: unknown;
let oldWrote = -1;
try { oldWrote = writeSessionProfile(oldDir, oldSet); } catch (e) { oldErr = e; }
check(!oldErr && oldWrote === 3, `an old saved profile is accepted and restored without Session Storage, wrote ${oldWrote} (${String(oldErr)})`);
check(!existsSync(join(oldDir, 'Default', 'Session Storage')), 'no Session Storage is written on restore');
check(['Login Data', 'Login Data-journal', 'Login Data For Account', 'Login Data For Account-journal', 'Web Data']
  .every((n) => !existsSync(join(oldDir, 'Default', n))), 'an old saved set holding credential files is restored without them');
check(readFileSync(join(oldDir, 'Default', 'Cookies'), 'utf8') === 'c', 'the cookies are restored as they were');
isClean(readFileSync(join(oldDir, 'Default', 'Preferences')), 'restore over HTTP');

// 6b. the write-back never carries Session Storage, and its Preferences is clean
const liveOld = mkdtempSync(join(tmpdir(), 'session-store-live-'));
mkdirSync(join(liveOld, 'Default', 'Session Storage'), { recursive: true });
mkdirSync(join(liveOld, 'Default', 'Local Storage', 'leveldb'), { recursive: true });
writeFileSync(join(liveOld, 'Default', 'Session Storage', 'MANIFEST-000001'), 'm');
writeFileSync(join(liveOld, 'Default', 'Session Storage', '000005.ldb'), 'meeting-tab-state');
writeFileSync(join(liveOld, 'Default', 'Local Storage', 'leveldb', '000003.log'), 'ls');
writeFileSync(join(liveOld, 'Default', 'Cookies'), 'c');
for (const n of ['Login Data', 'Login Data-journal', 'Login Data For Account', 'Login Data For Account-journal', 'Web Data']) {
  writeFileSync(join(liveOld, 'Default', n), PASSWORD_BYTES);
}
writeFileSync(join(liveOld, 'Default', 'Preferences'), JSON.stringify(oldPrefs));
const wb = readSessionProfile(liveOld);
check(JSON.stringify(wb.map((f) => f.path)) === JSON.stringify(['Default/Cookies', 'Default/Preferences', 'Default/Local Storage/leveldb/000003.log']),
  `write-back carries cookies, Preferences and Local Storage only, got ${JSON.stringify(wb.map((f) => f.path))}`);
isClean(wb.find((f) => f.path === 'Default/Preferences')?.data ?? '', 'write-back');
check(!collectSessionProfile(liveOld).some((f) => f.path.startsWith('Default/Session Storage/')), 'collect never names Session Storage');
check(!collectSessionProfile(liveOld).some((f) => CREDENTIAL_FILES.includes(f.path)), 'collect (write-back, operator upload, local save) never names a credential file');
const savedOut = mkdtempSync(join(tmpdir(), 'session-store-saveout-'));
saveSessionLocal(savedOut, liveOld);
check(!existsSync(join(savedOut, 'Default', 'Login Data')) && !existsSync(join(savedOut, 'Default', 'Web Data')), 'a local save carries no credential file');
const loadedIn = mkdtempSync(join(tmpdir(), 'session-store-loadin-'));
loadSessionLocal(liveOld, loadedIn);
check(!existsSync(join(loadedIn, 'Default', 'Login Data')) && !existsSync(join(loadedIn, 'Default', 'Login Data For Account')), 'a local load restores no credential file');
check(!logged.some((l) => l.includes(PASSWORD_BYTES)), 'no log line carries a credential file\'s content');
console.log = realLog;
// a fresh sign-in profile (the person types the password there): no password manager, no autofill
const signinDir = mkdtempSync(join(tmpdir(), 'session-store-signin-'));
prepareSignInProfile(signinDir);
{ const f = JSON.parse(readFileSync(join(signinDir, 'Default', 'Preferences'), 'utf8'));
  check(f.credentials_enable_service === false && f.credentials_enable_autosignin === false && f.profile?.password_manager_leak_detection === false
    && f.autofill?.profile_enabled === false && f.autofill?.credit_card_enabled === false, 'a fresh sign-in profile: no password manager, no autofill'); }
writeFileSync(join(signinDir, 'Default', 'Preferences'), JSON.stringify({ ...oldPrefs, credentials_enable_service: true }));
prepareSignInProfile(signinDir);
isClean(readFileSync(join(signinDir, 'Default', 'Preferences')), 'an existing sign-in profile');
for (const d of [savedOut, loadedIn, signinDir]) rmSync(d, { recursive: true, force: true });

// 6c. the S3 restore of an old stored copy leaves Session Storage in the store and cleans Preferences
installFakeAws('ok');
process.env.PATH = withFakePath;
writeFileSync(listingFile, JSON.stringify({ Contents: oldSet.map((f) => ({ Key: `${base}/${f.path}`, Size: f.data.length })) }));
resetLog();
const s3Old = mkdtempSync(join(tmpdir(), 'session-store-s3old-'));
mkdirSync(join(s3Old, 'Default'), { recursive: true });
writeFileSync(join(s3Old, 'Default', 'Preferences'), JSON.stringify(oldPrefs));   // what the fake sync "downloaded"
syncBrowserDataFromS3(config, s3Old);
const s3Includes = flagValues(calls()[1] ?? [], '--include');
check(s3Includes.length === 3 && !s3Includes.some((i) => i.includes('Session Storage')), `S3 restore never downloads Session Storage, got ${JSON.stringify(s3Includes)}`);
isClean(readFileSync(join(s3Old, 'Default', 'Preferences')), 'S3 restore');
process.env.PATH = realPath;
rmSync(listingFile, { force: true });

// 6d. a local load cleans Preferences too
const localSaved = mkdtempSync(join(tmpdir(), 'session-store-localsaved-'));
const localLive = mkdtempSync(join(tmpdir(), 'session-store-locallive-'));
mkdirSync(join(localSaved, 'Default'), { recursive: true });
writeFileSync(join(localSaved, 'Default', 'Preferences'), JSON.stringify(oldPrefs));
check(loadSessionLocal(localSaved, localLive) === 1, 'local load copies Preferences');
isClean(readFileSync(join(localLive, 'Default', 'Preferences')), 'local load');
for (const d of [oldDir, liveOld, s3Old, localSaved, localLive]) rmSync(d, { recursive: true, force: true });

// ── 7. every aws call carries a region ──────────────────────────────────────
const regions = (): string[] => (existsSync(regionFile) ? readFileSync(regionFile, 'utf8').split('\n').filter((l) => l) : []);
const operatorRegion = process.env.AWS_DEFAULT_REGION;
installFakeAws('ok');
process.env.PATH = withFakePath;
for (const [set, expected] of [[undefined, 'us-east-1'], ['eu-west-2', 'eu-west-2']] as const) {
  if (set === undefined) delete process.env.AWS_DEFAULT_REGION; else process.env.AWS_DEFAULT_REGION = set;
  rmSync(regionFile, { force: true });
  const regionDir = mkdtempSync(join(tmpdir(), 'session-store-region-'));
  syncBrowserDataFromS3(config, regionDir);
  mkdirSync(join(regionDir, 'Default'), { recursive: true });
  writeFileSync(join(regionDir, 'Default', 'Cookies'), 'c');
  syncBrowserDataToS3(config, regionDir);
  const seen = regions();
  check(seen.length >= 2, `region: expected at least a listing and an upload, got ${seen.length} aws call(s)`);
  check(seen.every((r) => r === expected),
    `region: every aws call must run with AWS_DEFAULT_REGION=${expected}, got ${JSON.stringify(seen)}`);
  rmSync(regionDir, { recursive: true, force: true });
}
if (operatorRegion === undefined) delete process.env.AWS_DEFAULT_REGION; else process.env.AWS_DEFAULT_REGION = operatorRegion;
process.env.PATH = realPath;

// ── verdict ─────────────────────────────────────────────────────────────────
for (const d of [work, liveDir, restoreDir, saved]) rmSync(d, { recursive: true, force: true });
if (fails.length) {
  console.error(`session-store.test FAILED (${fails.length}):`);
  for (const f of fails) console.error(`  ✗ ${f}`);
  process.exit(1);
}
console.log('session-store.test OK — restore and upload move the session profile only; restore fail-loud + typed; upload warn-only.');
