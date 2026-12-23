/**
 * The durable copy of a session in a local folder, for the desktop and for development without S3.
 */
import { existsSync, mkdirSync, copyFileSync } from 'fs';
import { join, dirname } from 'path';
import { normalizeProfileDir } from './preferences';
import { BROWSER_DATA_DIR } from './profile-dir';
import { collectSessionProfile } from './profile-files';

// ── Local backend (desktop/dev, no S3 creds) ─────────────────────────────

/** Copy the session files of one folder into another; a file that fails is logged and skipped. */
function copyProfile(srcDir: string, destDir: string, verb: 'save' | 'load'): number {
  let n = 0;
  for (const f of collectSessionProfile(srcDir)) {
    const dst = join(destDir, ...f.path.split('/'));
    try {
      mkdirSync(dirname(dst), { recursive: true });
      copyFileSync(f.abs, dst);
      n++;
    } catch (err: any) {
      console.log(`[session-store] ${verb} skip ${f.path}: ${err.message}`);
    }
  }
  return n;
}

/** Copy the session files out of a live profile folder into `destDir`. Returns how many were copied. */
export function saveSessionLocal(destDir: string, srcDataDir: string = BROWSER_DATA_DIR): number {
  mkdirSync(destDir, { recursive: true });
  const n = copyProfile(srcDataDir, destDir, 'save');
  console.log(`[session-store] Saved ${n} session profile file(s) → ${destDir}`);
  return n;
}

/** Copy a saved session into a profile folder before launch, then normalise Preferences. 0 if none is saved. */
export function loadSessionLocal(srcDir: string, destDataDir: string = BROWSER_DATA_DIR): number {
  if (!existsSync(srcDir)) { console.log(`[session-store] no saved session at ${srcDir}`); return 0; }
  mkdirSync(destDataDir, { recursive: true });
  const n = copyProfile(srcDir, destDataDir, 'load');
  normalizeProfileDir(destDataDir);
  console.log(`[session-store] Loaded ${n} session profile file(s) ← ${srcDir}`);
  return n;
}
