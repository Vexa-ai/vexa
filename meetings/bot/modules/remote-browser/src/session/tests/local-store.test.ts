/** A local copy of a session holds the carried profile files and nothing else, in both directions. */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { loadSessionLocal, saveSessionLocal } from '../local-store';
import { check, isClean, makeLiveProfile, makeOldLiveProfile, oldPrefs, tempDir, finish } from './support';

const liveDir = makeLiveProfile();
const saved = tempDir();
check(saveSessionLocal(saved, liveDir) === 3, 'local save copies the 3 profile files');
check(!existsSync(join(saved, 'Default', 'Extensions')) && !existsSync(join(saved, 'Default', 'Web Data')),
  'local save leaves non-profile files and links behind');

const liveOld = makeOldLiveProfile();
const savedOut = tempDir();
saveSessionLocal(savedOut, liveOld);
check(!existsSync(join(savedOut, 'Default', 'Login Data')) && !existsSync(join(savedOut, 'Default', 'Web Data')), 'a local save carries no credential file');
const loadedIn = tempDir();
loadSessionLocal(liveOld, loadedIn);
check(!existsSync(join(loadedIn, 'Default', 'Login Data')) && !existsSync(join(loadedIn, 'Default', 'Login Data For Account')), 'a local load restores no credential file');
// a local load cleans Preferences too
const localSaved = tempDir();
const localLive = tempDir();
mkdirSync(join(localSaved, 'Default'), { recursive: true });
writeFileSync(join(localSaved, 'Default', 'Preferences'), JSON.stringify(oldPrefs));
check(loadSessionLocal(localSaved, localLive) === 1, 'local load copies Preferences');
isClean(readFileSync(join(localLive, 'Default', 'Preferences')), 'local load');

finish('session local-store');
