/** What the session tests share: old saved accounts, a live profile, and the checks they print. */
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';
import { isDeepStrictEqual } from 'util';

const fails: string[] = [];
export const check = (cond: boolean, msg: string) => { if (!cond) fails.push(msg); };

const made: string[] = [];
/** A new temporary folder, removed by finish(). */
export function tempDir(): string {
  const dir = mkdtempSync(join(tmpdir(), 'session-test-'));
  made.push(dir);
  return dir;
}

/** Remove the temporary folders and print the outcome; the process exits 1 if any check failed. */
export function finish(suite: string): void {
  for (const dir of made) rmSync(dir, { recursive: true, force: true });
  if (fails.length) {
    console.error(`${suite} FAILED (${fails.length}):`);
    for (const f of fails) console.error(`  ✗ ${f}`);
    process.exit(1);
  }
  console.log(`${suite} OK`);
}

// A saved account written by an earlier version: Session Storage files and a Preferences left "crashed",
// set to restore the last session and to open an old meeting URL on start.
export const oldPrefs = {
  profile: { exit_type: 'Crashed', exited_cleanly: false, name: 'Bot' },
  session: { restore_on_startup: 1, startup_urls: ['https://zoom.us/wc/join/111'], other: 'kept' },
  account_info: [{ email: 'bot@example.test' }],
  intl: { accept_languages: 'en-US' },
};
export const isClean = (data: Buffer | string, why: string): void => {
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
export const PASSWORD_BYTES = 'hunter2-PASSWORD-BYTES';
export const oldSet = [
  { path: 'Default/Cookies', data: Buffer.from('c') },
  { path: 'Default/Preferences', data: Buffer.from(JSON.stringify(oldPrefs)) },
  { path: 'Default/Local Storage/leveldb/000003.log', data: Buffer.from('ls') },
  { path: 'Default/Session Storage/MANIFEST-000001', data: Buffer.from('m') },
  { path: 'Default/Session Storage/000005.ldb', data: Buffer.from('tab') },
  ...['Default/Login Data', 'Default/Login Data-journal', 'Default/Login Data For Account',
    'Default/Login Data For Account-journal', 'Default/Web Data'].map((path) => ({ path, data: Buffer.from(PASSWORD_BYTES) })),
];

/** A live profile folder: three profile files among an extension, a cache, a lock and links at profile names. */
export function makeLiveProfile(): string {
  const liveDir = tempDir();
  const work = tempDir();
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
  return liveDir;
}

/** A live profile left by an old account: Session Storage, credential files and unclean Preferences. */
export function makeOldLiveProfile(): string {
  const liveOld = tempDir();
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
  return liveOld;
}
