/**
 * A session in a profile folder: find its files, read them, or write a received set, every path
 * and size checked against the profile.
 *
 * Only regular files in real directories count. A symlink is never followed, in either direction.
 */
import { mkdirSync, readdirSync, lstatSync, readFileSync, writeFileSync } from 'fs';
import { join } from 'path';
import { SessionSyncError } from './errors';
import { PREFERENCES, normalizePreferences } from './preferences';
import { SESSION_PROFILE, isSessionProfilePath, SESSION_STATE_DIRS, isCarriedProfilePath } from './profile';
import { realDirChain } from './real-dir';

/** One session file found in a profile folder. */
export interface ProfileFile {
  /** Profile-relative, "/"-separated. */
  path: string;
  /** Absolute path on disk. */
  abs: string;
  size: number;
}

/**
 * The carried session files present in `dataDir`, within the profile's limits (per file, in total,
 * in number). A file over a limit is skipped and logged. Order is fixed: the exact files first,
 * then each LevelDB folder by name.
 */
export function collectSessionProfile(dataDir: string): ProfileFile[] {
  const out: ProfileFile[] = [];
  let total = 0;
  const consider = (rel: string): void => {
    if (!isCarriedProfilePath(rel)) return;   // no Session Storage, no credential file
    if (!realDirChain(dataDir, rel.split('/').slice(0, -1).join('/'))) return;
    const abs = join(dataDir, ...rel.split('/'));
    let st;
    try { st = lstatSync(abs); } catch { return; }
    if (!st.isFile()) {
      console.log(`[session-store] skip ${rel}: not a regular file`);
      return;
    }
    if (st.size > SESSION_PROFILE.maxFileBytes) {
      console.log(`[session-store] skip ${rel}: ${st.size} bytes exceeds ${SESSION_PROFILE.maxFileBytes}`);
      return;
    }
    if (out.length >= SESSION_PROFILE.maxFiles || total + st.size > SESSION_PROFILE.maxTotalBytes) {
      console.log(`[session-store] skip ${rel}: the session profile is already at its size or file limit`);
      return;
    }
    out.push({ path: rel, abs, size: st.size });
    total += st.size;
  };
  for (const f of SESSION_PROFILE.files) consider(f);
  for (const d of SESSION_PROFILE.leveldbDirs) {
    if (SESSION_STATE_DIRS.includes(d)) continue;   // carried by no copy (isCarriedProfilePath)
    if (!realDirChain(dataDir, d)) continue;
    let names: string[];
    try { names = readdirSync(join(dataDir, ...d.split('/'))).sort(); } catch { continue; }
    for (const n of names) consider(`${d}/${n}`);
  }
  return out;
}

/**
 * The same files with their bytes: the body of a bot's write-back to meeting-api.
 * Preferences is returned normalised. A file that grew past the limit since the scan is left out.
 */
export function readSessionProfile(dataDir: string): Array<{ path: string; data: Buffer }> {
  const out: Array<{ path: string; data: Buffer }> = [];
  for (const f of collectSessionProfile(dataDir)) {
    let data: Buffer;
    try { data = readFileSync(f.abs); } catch { continue; }
    if (data.length > SESSION_PROFILE.maxFileBytes) continue;
    if (f.path === PREFERENCES) data = normalizePreferences(data);
    out.push({ path: f.path, data });
  }
  return out;
}

/**
 * Write a session received in memory into `dataDir`. Returns the number of files written.
 *
 * The whole set is checked before anything is written, and one bad entry refuses all of it:
 * throws SessionSyncError("session-restore") with one of the reasons below. Of an accepted set,
 * tab state and credential files are not written and Preferences is written normalised, so an
 * account saved under older rules opens clean with no new sign-in.
 */
export function writeSessionProfile(dataDir: string, files: ReadonlyArray<{ path: string; data: Buffer }>): number {
  const refuse = (detail: string): never => { throw new SessionSyncError('session-restore', detail); };
  if (!Array.isArray(files)) refuse('the restored profile is not a list of files');
  if (files.length > SESSION_PROFILE.maxFiles) refuse(`the restored profile names ${files.length} files, over ${SESSION_PROFILE.maxFiles}`);
  const seen = new Set<string>();
  let total = 0;
  files.forEach((f, i) => {
    if (!f || !isSessionProfilePath(f.path)) refuse(`entry ${i} is not a session profile path`);
    if (seen.has(f.path)) refuse(`entry ${i} names a path twice`);
    seen.add(f.path);
    if (!Buffer.isBuffer(f.data)) refuse(`entry ${i} carries no bytes`);
    if (f.data.length > SESSION_PROFILE.maxFileBytes) refuse(`entry ${i} is over ${SESSION_PROFILE.maxFileBytes} bytes`);
    total += f.data.length;
  });
  if (total > SESSION_PROFILE.maxTotalBytes) refuse(`the restored profile is over ${SESSION_PROFILE.maxTotalBytes} bytes`);
  mkdirSync(dataDir, { recursive: true });
  let written = 0;
  for (const f of files) {
    if (!isCarriedProfilePath(f.path)) continue;
    const parts = f.path.split('/');
    let cur = dataDir;
    for (const part of parts.slice(0, -1)) {
      cur = join(cur, part);
      let st;
      try { st = lstatSync(cur); } catch { st = undefined; }
      if (!st) mkdirSync(cur);
      else if (!st.isDirectory() || st.isSymbolicLink()) refuse(`a parent of ${f.path} is not a real directory`);
    }
    const abs = join(dataDir, ...parts);
    let st;
    try { st = lstatSync(abs); } catch { st = undefined; }
    if (st && !st.isFile()) refuse(`${f.path} exists and is not a regular file`);
    writeFileSync(abs, f.path === PREFERENCES ? normalizePreferences(f.data) : f.data, { mode: 0o600 });
    written++;
  }
  return written;
}
