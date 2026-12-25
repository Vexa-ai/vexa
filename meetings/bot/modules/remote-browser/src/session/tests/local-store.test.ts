/** A local copy of a session holds the carried profile files and nothing else. */
import { existsSync } from 'fs';
import { join } from 'path';
import { saveSessionLocal } from '../local-store';
import { check, makeLiveProfile, makeOldLiveProfile, tempDir, finish } from './support';

const liveDir = makeLiveProfile();
const saved = tempDir();
check(saveSessionLocal(saved, liveDir) === 3, 'local save copies the 3 profile files');
check(!existsSync(join(saved, 'Default', 'Extensions')) && !existsSync(join(saved, 'Default', 'Web Data')),
  'local save leaves non-profile files and links behind');

const liveOld = makeOldLiveProfile();
const savedOut = tempDir();
saveSessionLocal(savedOut, liveOld);
check(!existsSync(join(savedOut, 'Default', 'Login Data')) && !existsSync(join(savedOut, 'Default', 'Web Data')), 'a local save carries no credential file');

finish('session local-store');
