/**
 * Which page capture script this launch injects (window.VexaBrowserUtils): the signed bundle its hot
 * configuration names (signed-bundle.ts), or the file built into the image.
 *
 * Before a bundle is used it is evaluated once outside the page and must offer everything the image's own
 * script offers: a script that does not parse, or lacks a function the bot calls in the page, is refused
 * here instead of leaving a meeting without audio.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import vm from 'node:vm';
import { HOT_DIR, type HotBundleSpec } from '../hot/env.js';
import { Fallback, loadBundle, type BundleReport, type LoadOptions } from '../hot/signed-bundle.js';

export const BROWSER_UTILS_PATH = process.env.VEXA_BROWSER_UTILS_PATH ?? '/app/browser-utils.global.js';

/** What the page receives: the image's file, or a verified bundle's source. */
export type CaptureScript = { path: string } | { content: string };

export function captureApi(): number {
  try { return Number(JSON.parse(readFileSync(join(HOT_DIR, 'capture-api.json'), 'utf8')).api); }
  catch { return 0; }                  // unreadable: no bundle matches, the image's script runs
}

/** The functions a capture script defines on window.VexaBrowserUtils. */
export function captureExports(source: string): string[] {
  const quiet = { log() {}, warn() {}, error() {}, info() {}, debug() {} };
  const realm: Record<string, unknown> = { console: quiet };
  vm.runInNewContext(source, realm, { timeout: 5_000 });
  const utils = realm.VexaBrowserUtils as Record<string, unknown> | undefined;
  return Object.keys(utils ?? {}).filter((k) => utils![k] !== undefined);
}

export async function loadCaptureScript(
  spec: HotBundleSpec | undefined, opts: LoadOptions & { imagePath?: string } = {},
): Promise<{ script: CaptureScript; report: BundleReport }> {
  const path = opts.imagePath ?? BROWSER_UTILS_PATH;
  const { value, report } = await loadBundle<CaptureScript>('capture', spec, spec ? captureApi() : 0, { path }, (bytes) => {
    const content = bytes.toString('utf8');
    const has = new Set(captureExports(content));
    const missing = captureExports(readFileSync(path, 'utf8')).filter((k) => !has.has(k));
    if (missing.length || !has.size) throw new Fallback('missing_exports', missing.join(', ') || 'no VexaBrowserUtils');
    return { content };
  }, opts);
  return { script: value, report };
}
