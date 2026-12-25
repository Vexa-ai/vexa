/**
 * The one place a browser is launched on a profile folder.
 *
 * A browser launched on a profile folder reads the cookies and local storage in it, which is what
 * makes a stored sign-in work. The launch keeps Chromium's sandbox on wherever it can start, gives
 * the browser only the environment it needs, and hands the caller exactly one blank page.
 */
import { chromium } from 'playwright-extra';
import StealthPlugin from 'puppeteer-extra-plugin-stealth';
import type { BrowserContext, Page } from 'playwright';
import { BROWSER_DATA_DIR } from './session/profile-dir';
import { browserEnv, launchWithSandbox, NO_SANDBOX_ARGS } from './sandbox';

// Anti-detection: register the stealth evasions ONCE — playwright-extra's `chromium` then applies
// them to every launchPersistentContext below. The two launch flags we already set
// (--disable-blink-features=AutomationControlled + stripping --enable-automation) only mask
// navigator.webdriver; the stealth plugin patches the rest of the fingerprint surface Google Meet's
// anti-abuse reads to bucket a bot into "With potential risks" — navigator.plugins/languages,
// WebGL vendor/renderer, chrome.runtime, permissions, iframe.contentWindow, and more.
let stealthRegistered = false;

/** Whether the bot's browser hides that it is automated. The operator's choice (BOT_HIDE_AUTOMATION):
 *  on unless it is set to 0, false, no or off. Off, meeting pages see the browser as it is. */
export function hidesAutomation(env: NodeJS.ProcessEnv = process.env): boolean {
  return !['0', 'false', 'no', 'off'].includes((env.BOT_HIDE_AUTOMATION ?? '').trim().toLowerCase());
}

const AUTOMATION_FLAG = '--disable-blink-features=AutomationControlled';

/** How to launch a browser on a profile. */
export interface LaunchPersistentOptions {
  /** Chromium profile dir — the durable session lives here. Defaults to BROWSER_DATA_DIR. */
  dataDir?: string;
  /** Launch flags — getBrowserSessionArgs() (VNC) or getAuthenticatedBrowserArgs() (bot). Neither
   *  turns the sandbox off; a test harness that must may pass --no-sandbox itself. */
  args: string[];
  /** Headed by default (Xvfb under VNC); pass true only for headless contexts. */
  headless?: boolean;
  /** UI locale of the context — navigator.language / Accept-Language. Defaults to
   *  en-US: the meeting bots' browser is pinned to English (@vexa/join's
   *  shared/ui-locale.ts), byte-identical to the --lang launch flag the caller
   *  passes in args. */
  locale?: string;
  /** The caller handles SIGTERM/SIGINT/SIGHUP and closes the browser itself. Playwright otherwise closes
   *  Chromium on the signal, before a bot has left its meeting. */
  ownSignals?: boolean;
}

/**
 * Launch Chromium on `dataDir` and return its context, one blank page, and whether it runs
 * sandboxed. The browser gets browserEnv(), never the caller's own environment.
 */
export async function launchPersistentBrowser(
  opts: LaunchPersistentOptions,
): Promise<{ context: BrowserContext; page: Page; sandboxed: boolean }> {
  const dataDir = opts.dataDir ?? BROWSER_DATA_DIR;
  const locale = opts.locale ?? 'en-US';
  const callerOff = opts.args.includes('--no-sandbox');
  const hide = hidesAutomation();
  if (hide && !stealthRegistered) {
    chromium.use(StealthPlugin());
    stealthRegistered = true;
  }
  const args = hide ? opts.args : opts.args.filter((a) => a !== AUTOMATION_FLAG);
  const { result: context, sandboxed } = await launchWithSandbox(opts.args, (sandbox) =>
    chromium.launchPersistentContext(dataDir, {
      headless: opts.headless ?? false,
      chromiumSandbox: sandbox,
      ignoreDefaultArgs: ['--enable-automation'],
      args: [...(sandbox || callerOff ? [] : NO_SANDBOX_ARGS), ...args],
      env: browserEnv(),
      viewport: null,
      locale,
      ...(opts.ownSignals ? { handleSIGTERM: false, handleSIGINT: false, handleSIGHUP: false } : {}),
    }));
  // A step that fails after Chromium started closes it: the caller never gets the context to close.
  try {
    return await preparePage(context as BrowserContext, hide, sandboxed);
  } catch (e) {
    await context.close().catch(() => { /* best-effort */ });
    throw e;
  }
}

/** Patch what the page reveals of automation (when `hide`) and leave one blank page. */
async function preparePage(context: BrowserContext, hide: boolean, sandboxed: boolean): Promise<{ context: BrowserContext; page: Page; sandboxed: boolean }> {
  // Anti-detection the stealth plugin misses under playwright-extra. Measured live (with stealth
  // active) that the bot's browser still leaks the tells below; patch them on every frame/navigation.
  if (hide) await context.addInitScript(() => {
    const g: any = globalThis;
    // WebGL: the container has NO GPU, so ANGLE falls back to SwiftShader — a strong "server/VM/bot"
    // signal Google Meet's anti-abuse reads (and the reason toggling hardware-acceleration can't help:
    // there is no device to accelerate onto). Report a plausible real Intel/Mesa GPU consistent with
    // the Linux UA for the UNMASKED vendor (37445) / renderer (37446) parameters. Covers WebGL1+2.
    const spoof: Record<number, string> = {
      37445: 'Google Inc. (Intel)',
      37446: 'ANGLE (Intel, Mesa Intel(R) UHD Graphics 630 (CFL GT2), OpenGL 4.6)',
    };
    const patchGL = (proto: any): void => {
      if (!proto || !proto.getParameter) return;
      const orig = proto.getParameter;
      const wrapped = function (this: any, param: number): any {
        return param in spoof ? spoof[param] : orig.call(this, param);
      };
      try { (wrapped as any).toString = orig.toString.bind(orig); } catch { /* keep going */ }
      proto.getParameter = wrapped;
    };
    patchGL(g.WebGLRenderingContext && g.WebGLRenderingContext.prototype);
    patchGL(g.WebGL2RenderingContext && g.WebGL2RenderingContext.prototype);
    // navigator.deviceMemory: real Chrome exposes it; absent on the bot.
    try {
      if (g.navigator && g.navigator.deviceMemory === undefined) {
        Object.defineProperty(g.navigator, 'deviceMemory', { get: () => 8, configurable: true });
      }
    } catch { /* best-effort */ }
    // chrome.runtime: window.chrome is present (stealth) but runtime is missing — a headless tell.
    try {
      if (g.chrome && !g.chrome.runtime) {
        g.chrome.runtime = { id: undefined, connect: () => {}, sendMessage: () => {} };
      }
    } catch { /* best-effort */ }
  });

  const page = await keepOneBlankPage(context);
  return { context, page, sandboxed };
}

/** A page's URL as a launch may log it: its host only. `about:blank` and an empty URL stay as they are. */
export function pageHost(raw: string): string {
  if (!raw) return '(empty)';
  if (raw === 'about:blank') return raw;
  try { return new URL(raw).hostname || new URL(raw).protocol.replace(/:$/, ''); } catch { return '(unreadable)'; }
}

/**
 * Leave exactly one page, on about:blank. A restored profile can make Chromium reopen pages of an
 * earlier run: every page but the first is closed and the first is blanked before anyone uses it.
 * Logs one line with the page count and each page's host only. A failed close or navigation is
 * logged and never thrown.
 */
export async function keepOneBlankPage(
  context: Pick<BrowserContext, 'pages' | 'newPage'>,
  log: (line: string) => void = (l) => console.log(l),
): Promise<Page> {
  const pages = context.pages();
  log(`[remote-browser] launch: ${pages.length} page(s) open at start: ${pages.map((p) => {
    try { return pageHost(p.url()); } catch { return '(unreadable)'; }
  }).join(', ') || 'none'}`);
  const page = pages.length > 0 ? pages[0] : await context.newPage();
  for (const extra of pages.slice(1)) {
    try { await extra.close(); } catch (e) { log(`[remote-browser] launch: could not close an extra page: ${String((e as Error)?.name || 'error')}`); }
  }
  let current = '';
  try { current = page.url(); } catch { /* read below as not blank */ }
  if (current !== 'about:blank') {
    try { await page.goto('about:blank'); } catch (e) { log(`[remote-browser] launch: could not blank the page: ${String((e as Error)?.name || 'error')}`); }
  }
  return page;
}
