/**
 * Refuses a path that passes through a symlink: a symlinked `Default/` would send reads and
 * writes of the profile somewhere else.
 */
import { lstatSync } from 'fs';
import { join } from 'path';

/** True when every directory from `root` (not included) down to `rel` exists and is a real directory. */
export function realDirChain(root: string, rel: string): boolean {
  let cur = root;
  for (const part of rel.split('/').filter(Boolean)) {
    cur = join(cur, part);
    try {
      const st = lstatSync(cur);
      if (!st.isDirectory() || st.isSymbolicLink()) return false;
    } catch {
      return false;
    }
  }
  return true;
}
