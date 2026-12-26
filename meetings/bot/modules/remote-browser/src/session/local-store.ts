/**
 * The sign-in's backup copy of a session in a local folder (provisionLogin's backupDir).
 */
import { mkdirSync, copyFileSync } from 'fs';
import { join, dirname } from 'path';
import { BROWSER_DATA_DIR } from './profile-dir';
import { collectSessionProfile } from './profile-files';

/** Copy the session files of one folder into another; a file that fails is logged and skipped. */
function copyProfile(srcDir: string, destDir: string): number {
  let n = 0;
  for (const f of collectSessionProfile(srcDir)) {
    const dst = join(destDir, ...f.path.split('/'));
    try {
      mkdirSync(dirname(dst), { recursive: true });
      copyFileSync(f.abs, dst);
      n++;
    } catch (err: any) {
      console.log(`[session-store] save skip ${f.path}: ${err.message}`);
    }
  }
  return n;
}

/** Copy the session files out of a live profile folder into `destDir`. Returns how many were copied. */
export function saveSessionLocal(destDir: string, srcDataDir: string = BROWSER_DATA_DIR): number {
  mkdirSync(destDir, { recursive: true });
  const n = copyProfile(srcDataDir, destDir);
  console.log(`[session-store] Saved ${n} session profile file(s) → ${destDir}`);
  return n;
}
