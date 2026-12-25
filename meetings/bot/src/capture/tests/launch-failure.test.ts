/**
 * A launch that fails leaves no profile folder and no browser behind: a meeting host refused before
 * launch, a browser that does not start, and a browser that starts and whose setup then fails (a
 * stand-in for Chromium, through the same launcher the bot uses).
 *
 * Run: npx tsx src/capture/tests/launch-failure.test.ts
 */
import { mkdtempSync, readdirSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const root = mkdtempSync(join(tmpdir(), 'launch-failure-'));
// Read by @vexa/remote-browser when it loads: every profile folder is made under `root`.
process.env.BROWSER_DATA_DIR = join(root, 'browser-data');
// No browser to start: the launch itself throws.
process.env.PLAYWRIGHT_BROWSERS_PATH = join(root, 'no-browsers');
delete process.env.DISPLAY;

const { launchBrowser } = await import('../browser-launch.js');

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const folders = (): string[] => readdirSync(root).filter((n) => n.startsWith('browser-data-'));

const guest = (meetingUrl: string) => ({ platform: 'jitsi', meetingUrl, authenticated: false }) as any;

async function failsWithoutFolder(name: string, meetingUrl: string): Promise<void> {
  let threw = false;
  try {
    const session = await launchBrowser(guest(meetingUrl));
    await session.close();
  } catch {
    threw = true;
  }
  check(`${name}: the launch fails`, threw);
  check(`${name}: no profile folder is left`, folders().length === 0, folders().join(', '));
}

await failsWithoutFolder('meeting host refused', 'http://meet.example.org/room');
await failsWithoutFolder('browser does not start', 'https://203.0.113.10/room');

// The browser starts (a stand-in context that accepts every call) and the page scripts then fail.
const launcher = createRequire(createRequire(import.meta.url).resolve('@vexa/remote-browser'));
const { chromium } = launcher('playwright-extra');
let closed = 0;
const page = new Proxy({ url: () => 'about:blank' } as Record<string, unknown>, {
  get: (t, k) => (k === 'then' ? undefined : k in t ? t[k as string] : async () => undefined),
});
const context = new Proxy({ pages: () => [page], close: async () => { closed++; } } as Record<string, unknown>, {
  get: (t, k) => (k === 'then' ? undefined : k in t ? t[k as string] : async () => undefined),
});
chromium.launchPersistentContext = async () => context;
const noCaptureScript = Promise.reject(new Error('no capture script'));
noCaptureScript.catch(() => { /* awaited by the launch */ });
let threw = false;
try {
  await launchBrowser(guest('https://203.0.113.10/room'), { captureScript: noCaptureScript });
} catch {
  threw = true;
}
check('setup fails after launch: the launch fails', threw);
check('setup fails after launch: the browser is closed', closed === 1, `closed ${closed}`);
check('setup fails after launch: no profile folder is left', folders().length === 0, folders().join(', '));

rmSync(root, { recursive: true, force: true });
if (failed) { console.log(`\n${failed} check(s) failed`); process.exit(1); }
console.log('\nall checks passed');
