/**
 * The live profile folder a browser runs on: where it is, one per browser, and cleaning up
 * after browsers that were killed.
 *
 * Trap: two browsers must never share a profile folder. Chromium locks it, and a second browser
 * started on a locked folder prints "Opening in existing browser session." and exits at once.
 */
import { existsSync, unlinkSync, mkdirSync, mkdtempSync, rmSync, readdirSync, readlinkSync, statSync } from 'fs';
import { join, dirname, basename } from 'path';

export const BROWSER_DATA_DIR = process.env.BROWSER_DATA_DIR || "/tmp/browser-data";

/**
 * A fresh profile folder of the caller's own: `${BROWSER_DATA_DIR}-XXXXXX`. Sweeps stale ones first.
 * The caller removes it with removeProfileDir() when its browser closes.
 */
export function makeEphemeralProfileDir(): string {
  mkdirSync(dirname(BROWSER_DATA_DIR), { recursive: true });
  sweepStaleProfileDirs();
  return mkdtempSync(`${BROWSER_DATA_DIR}-`);
}

function pidAlive(pid: number): boolean {
  try { process.kill(pid, 0); return true; } catch { return false; }
}

/**
 * Remove sibling profile folders whose browser is gone: the lock names a process that no longer
 * runs, or there is no lock and the folder is old. A killed browser never cleans up after itself,
 * so each new launch does. Never throws.
 */
export function sweepStaleProfileDirs(): void {
  const parent = dirname(BROWSER_DATA_DIR);
  const prefix = `${basename(BROWSER_DATA_DIR)}-`;
  let names: string[];
  try { names = readdirSync(parent).filter((n) => n.startsWith(prefix)); } catch { return; }
  for (const n of names) {
    const p = join(parent, n);
    try {
      let stale: boolean;
      try {
        const pid = Number(readlinkSync(join(p, 'SingletonLock')).split('-').pop());
        stale = !(pid > 0 && pidAlive(pid));
      } catch {
        stale = Date.now() - statSync(p).mtimeMs > 60 * 60 * 1000;
      }
      if (stale) rmSync(p, { recursive: true, force: true });
    } catch { /* best-effort */ }
  }
}

/** Remove a folder made by makeEphemeralProfileDir(). Never throws. */
export function removeProfileDir(dir: string): void {
  try { rmSync(dir, { recursive: true, force: true }); } catch { /* best-effort */ }
}

// ── Profile hygiene ───────────────────────────────────────────────────────

/** Delete Chromium's lock files left in a profile folder by a browser that did not exit cleanly. */
export function cleanStaleLocks(dir: string = BROWSER_DATA_DIR): void {
  const lockFiles = ['SingletonLock', 'SingletonCookie', 'SingletonSocket'];
  for (const f of lockFiles) {
    const p = join(dir, f);
    if (existsSync(p)) {
      try { unlinkSync(p); } catch {}
      console.log(`[session-store] Removed stale lock: ${f}`);
    }
  }
}

export function ensureBrowserDataDir(dir: string = BROWSER_DATA_DIR): void {
  mkdirSync(dir, { recursive: true });
}
