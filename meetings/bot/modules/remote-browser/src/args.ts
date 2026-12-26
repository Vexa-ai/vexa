/**
 * The Chromium launch flags of a browser that runs on a profile, and why some are left out.
 *
 * Left out on purpose: `--disable-web-security` and `--ignore-certificate-errors` (the meeting
 * platforms detect them and refuse the join), `--incognito` (an incognito window does not read the
 * profile's cookies, so the sign-in would be lost), and every flag that turns Chromium's sandbox
 * off (the launch decides that, in sandbox.ts).
 */

/** Flags that let a program attach to the browser over the Chrome DevTools Protocol, from the same
 *  machine only: whoever attaches holds everything the browser is signed in to. No origin is allowed
 *  either: a web page always names its origin and is refused, a program such as Playwright names none. */
export const CDP_DEBUG_ARGS = [
  '--remote-debugging-port=9222',
  '--remote-debugging-address=127.0.0.1',
];

/** Flags for a bot that joins a meeting on a stored session: a minimal set with fake media and no automation marker. */
export function getAuthenticatedBrowserArgs(): string[] {
  return [
    '--disable-blink-features=AutomationControlled',
    '--disable-infobars',
    '--disable-gpu',
    '--disable-features=IsolateOrigins,site-per-process',
    '--disable-site-isolation-trials',
    '--in-process-gpu',
    '--use-fake-ui-for-media-stream',
    '--use-file-for-fake-video-capture=/dev/null',
    '--disable-features=VizDisplayCompositor',
    '--password-store=basic',
  ];
}

/** Flags for a browser a person drives over VNC and an agent over CDP: a full-size window, no fake media, CDP_DEBUG_ARGS included. */
export function getBrowserSessionArgs(): string[] {
  return [
    '--disable-blink-features=AutomationControlled',
    '--use-fake-ui-for-media-stream',
    '--start-maximized',
    '--window-size=1920,1080',
    '--window-position=0,0',
    ...CDP_DEBUG_ARGS,
    '--password-store=basic',
  ];
}
