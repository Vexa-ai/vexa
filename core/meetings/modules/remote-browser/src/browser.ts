/**
 * browser — the one true persistent-context launch.
 *
 * A *persistent* context (vs a fresh newContext) is what makes authentication work:
 * cookies / localStorage / Login Data written into `dataDir` survive across launches.
 * Carved from the two byte-identical call sites in vexa-bot (browser-session.ts and
 * the index.ts authenticated branch) — same options, single source of truth.
 */
import { chromium as extraChromium } from 'playwright-extra';
import StealthPlugin from 'puppeteer-extra-plugin-stealth';
import { chromium as rawChromium, type BrowserContext, type Page } from 'playwright';
import { BROWSER_DATA_DIR } from './session-store';
import { browserEnv, launchWithSandbox, NO_SANDBOX_ARGS } from './sandbox';

/**
 * How anti-detection evasions are applied:
 *  - `'js'`     (default): `playwright-extra` + `StealthPlugin` + JS WebGL/deviceMemory initScript
 *                          (for stock Playwright Chromium).
 *  - `'native'`:           raw Playwright `chromium`, no JS stealth / WebGL initScript (for
 *                          C++-patched browsers like CloakBrowser or Camouwolf so JS spoofs
 *                          never conflict with native fingerprints).
 *  - `'none'`:             raw Playwright `chromium`, no stealth injections.
 */
export type BrowserStealthMode = 'js' | 'native' | 'none';

let stealthRegistered = false;
function getStealthChromium() {
  if (!stealthRegistered) {
    // Register once so every `'js'` launch applies playwright-extra stealth evasions.
    extraChromium.use(StealthPlugin());
    stealthRegistered = true;
  }
  return extraChromium;
}

export function resolveBrowserStealthMode(env: NodeJS.ProcessEnv = process.env): BrowserStealthMode {
  const raw = (env.VEXA_BROWSER_STEALTH_MODE ?? '').trim().toLowerCase();
  if (raw === 'native' || raw === 'none' || raw === 'js') return raw;
  return 'js';
}

export function resolveBrowserExecutablePath(env: NodeJS.ProcessEnv = process.env): string | undefined {
  const raw = (env.VEXA_BROWSER_EXECUTABLE_PATH ?? '').trim();
  return raw || undefined;
}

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
  /** Optional browser binary path; defaults to `VEXA_BROWSER_EXECUTABLE_PATH` (or bundled Chromium). */
  executablePath?: string;
  /** Optional stealth mode; defaults to `VEXA_BROWSER_STEALTH_MODE` (or `'js'`). */
  stealthMode?: BrowserStealthMode;
}

/**
 * Chromium's sandbox stays on wherever it can start (sandbox.ts: not as root, not where the host
 * refuses an unprivileged user namespace — then the launch says why it runs without), and the
 * browser gets only the environment it needs (sandbox.ts browserEnv), never the bot's own.
 */
export async function launchPersistentBrowser(
  opts: LaunchPersistentOptions,
): Promise<{ context: BrowserContext; page: Page; sandboxed: boolean }> {
  const dataDir = opts.dataDir ?? BROWSER_DATA_DIR;
  const locale = opts.locale ?? 'en-US';
  const executablePath = opts.executablePath ?? resolveBrowserExecutablePath();
  const stealthMode = opts.stealthMode ?? resolveBrowserStealthMode();
  const launcher = stealthMode === 'js' ? getStealthChromium() : rawChromium;
  const callerOff = opts.args.includes('--no-sandbox');
  if (executablePath || stealthMode !== 'js') {
    console.log(`[remote-browser] launch: executable=${executablePath ?? 'bundled'} stealth=${stealthMode}`);
  }
  const { result: context, sandboxed } = await launchWithSandbox(opts.args, (sandbox) =>
    launcher.launchPersistentContext(dataDir, {
      ...(executablePath ? { executablePath } : {}),
      headless: opts.headless ?? false,
      chromiumSandbox: sandbox,
      ignoreDefaultArgs: ['--enable-automation'],
      args: [...(sandbox || callerOff ? [] : NO_SANDBOX_ARGS), ...opts.args],
      env: browserEnv(),
      viewport: null,
      locale,
    }));
  if (stealthMode === 'js') {
    // Anti-detection the stealth plugin misses under playwright-extra. Measured live (with stealth
    // active) that the bot's browser still leaks the tells below; patch them on every frame/navigation.
    await context.addInitScript(() => {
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
  }

  const pages = context.pages();
  const page = pages.length > 0 ? pages[0] : await context.newPage();
  return { context: context as BrowserContext, page: page as Page, sandboxed };
}
