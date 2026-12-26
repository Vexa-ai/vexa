/** A session is taken from and put into a profile folder only as the profile allows; a bad set writes nothing. */
import { existsSync, readFileSync, readdirSync, symlinkSync } from 'fs';
import { join } from 'path';
import { SessionSyncError } from '../errors';
import { CREDENTIAL_FILES, SESSION_PROFILE } from '../profile';
import { collectSessionProfile, readSessionProfile, writeSessionProfile } from '../profile-files';
import { PASSWORD_BYTES, check, isClean, makeLiveProfile, makeOldLiveProfile, oldSet, tempDir, finish } from './support';

// ── collecting from a live profile ──────────────────────────────────────────
const liveDir = makeLiveProfile();
const collected = collectSessionProfile(liveDir).map((f) => f.path);
check(JSON.stringify(collected) === JSON.stringify(['Local State', 'Default/Cookies', 'Default/Local Storage/leveldb/000003.log']),
  `collect: only regular profile files, got ${JSON.stringify(collected)}`);
const body = readSessionProfile(liveDir);
check(body.length === 3 && body.find((f) => f.path === 'Default/Cookies')?.data.toString() === 'rotated-cookie-bytes',
  'readSessionProfile carries the bytes of exactly the collected files');

// ── an in-memory restore writes the profile only, and refuses a bad set whole ──
const memDir = tempDir();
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
  const dir = tempDir();
  let err: unknown;
  try { writeSessionProfile(dir, set); } catch (e) { err = e; }
  check(err instanceof SessionSyncError && (err as SessionSyncError).step === 'session-restore', `${why}: refused as a session-restore SessionSyncError`);
  check(readdirSync(dir).length === 0, `${why}: nothing is written when one entry is refused`);
}
const linkDir = tempDir();
const elsewhere = tempDir();
symlinkSync(elsewhere, join(linkDir, 'Default'));
let linkErr: unknown;
try { writeSessionProfile(linkDir, [good[1]]); } catch (e) { linkErr = e; }
check(linkErr instanceof SessionSyncError, 'a symlinked parent directory refuses the write');
check(readdirSync(elsewhere).length === 0, 'nothing is written through a symlinked parent');

// ── a profile saved by an earlier version ───────────────────────────────────
// the in-memory restore (a saved bot account over HTTP) cleans an old account without a new sign-in
const logged: string[] = [];
const realLog = console.log;
console.log = (...a: unknown[]) => { logged.push(a.map(String).join(' ')); realLog(...a); };
const oldDir = tempDir();
let oldErr: unknown;
let oldWrote = -1;
try { oldWrote = writeSessionProfile(oldDir, oldSet); } catch (e) { oldErr = e; }
check(!oldErr && oldWrote === 3, `an old saved profile is accepted and restored without Session Storage, wrote ${oldWrote} (${String(oldErr)})`);
check(!existsSync(join(oldDir, 'Default', 'Session Storage')), 'no Session Storage is written on restore');
check(['Login Data', 'Login Data-journal', 'Login Data For Account', 'Login Data For Account-journal', 'Web Data']
  .every((n) => !existsSync(join(oldDir, 'Default', n))), 'an old saved set holding credential files is restored without them');
check(readFileSync(join(oldDir, 'Default', 'Cookies'), 'utf8') === 'c', 'the cookies are restored as they were');
isClean(readFileSync(join(oldDir, 'Default', 'Preferences')), 'restore over HTTP');

// the write-back never carries Session Storage, and its Preferences is clean
const liveOld = makeOldLiveProfile();
const wb = readSessionProfile(liveOld);
check(JSON.stringify(wb.map((f) => f.path)) === JSON.stringify(['Default/Cookies', 'Default/Preferences', 'Default/Local Storage/leveldb/000003.log']),
  `write-back carries cookies, Preferences and Local Storage only, got ${JSON.stringify(wb.map((f) => f.path))}`);
isClean(wb.find((f) => f.path === 'Default/Preferences')?.data ?? '', 'write-back');
check(!collectSessionProfile(liveOld).some((f) => f.path.startsWith('Default/Session Storage/')), 'collect never names Session Storage');
check(!collectSessionProfile(liveOld).some((f) => CREDENTIAL_FILES.includes(f.path)), 'collect (write-back, operator upload, local save) never names a credential file');
check(!logged.some((l) => l.includes(PASSWORD_BYTES)), 'no log line carries a credential file\'s content');
console.log = realLog;

finish('session profile-files');
