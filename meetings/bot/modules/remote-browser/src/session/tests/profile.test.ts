/** The path test answers every vector of the session-profile.v1 contract, and a session carries neither tab state nor credential files. */
import { readFileSync, readdirSync } from 'fs';
import { join } from 'path';
import { isDeepStrictEqual } from 'util';
import { CREDENTIAL_FILES, SESSION_PROFILE, SESSION_STATE_DIRS, isCarriedProfilePath, isSessionProfilePath } from '../profile';
import { check, finish } from './support';

// ── the path rule ────────────────────────────────────────────────────────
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
check(!isSessionProfilePath('Default/Sessions/Session_13300000000000000') && !isSessionProfilePath('Default/Current Session')
  && !isSessionProfilePath('Default/Current Tabs'), 'no tab-restore file is a profile path (continue reopens nothing)');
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

// ── what a session carries ──────────────────────────────────────────────────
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

finish('session profile');
