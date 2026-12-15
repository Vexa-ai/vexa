/**
 * validate — "are we actually logged in?" for a restored session.
 *
 * Heuristic, deliberately: navigate to the platform's account page and decide from
 * (a) whether we landed on a sign-in URL and (b) whether a known session cookie is
 * present. Both must agree for loggedIn=true. The cookie names / URL markers below
 * are the refinement surface — tighten them per platform once observed live.
 */
import type { Page } from 'playwright';
import { AuthPlatform, LoginStatus } from './types';

/** Where to navigate to probe logged-in state (an auth-gated account page). */
const ACCOUNT_URLS: Record<AuthPlatform, string> = {
  zoom: 'https://zoom.us/profile',
  google: 'https://myaccount.google.com/',
  teams: 'https://teams.microsoft.com/',
};

/** If the final URL contains any of these, we were bounced to a login page. */
const SIGNIN_URL_MARKERS: Record<AuthPlatform, string[]> = {
  zoom: ['/signin', '/login'],
  google: ['accounts.google.com/signin', 'accounts.google.com/ServiceLogin', '/ServiceLogin'],
  teams: ['login.microsoftonline.com', 'login.live.com', '/_#/login'],
};

/** Cookie names whose presence indicates a live session for the platform.
 *  Teams intentionally excludes ESTSAUTHLIGHT (a lightweight user-hint cookie that stays present
 *  even after Entra ID invalidates the session with AADSTS50058). */
export const AUTH_COOKIES: Record<AuthPlatform, string[]> = {
  zoom: ['_zm_ssid', 'zm_aid'],
  google: ['SID', '__Secure-1PSID', 'SAPISID'],
  teams: ['ESTSAUTHPERSISTENT', 'ESTSAUTH'],
};

/** Where to send a human to sign in. */
export const AUTH_LOGIN_URLS: Record<AuthPlatform, string> = {
  zoom: 'https://zoom.us/signin',
  google: 'https://accounts.google.com/',
  teams: 'https://teams.microsoft.com/',
};

/** In-page Teams v2 signed-out probe: Teams v2 stays on https://teams.microsoft.com/v2/ and shows
 *  an in-page banner/modal ("We need you to sign in again" / "Sign in to join the meeting") instead
 *  of redirecting to login.microsoftonline.com when Entra ID rejects silent token refresh. */
const TEAMS_DOM_STATE_PROBE = `(() => {
  const text = ((document.body && document.body.innerText) || '').replace(/\\s+/g, ' ');
  if (/we need you to sign in again|sign in to join the meeting|to join this teams meeting, you need to be signed in|your session has expired/i.test(text)) {
    return 'signed_out';
  }
  const hasAppShell = !!(
    document.querySelector('[data-tid="me-control-avatar"], [data-tid="app-bar-wrapper"], button[aria-label*="Account manager"]')
  );
  return hasAppShell ? 'app_ready' : 'loading';
})()`;

const TEAMS_SETTLE_TIMEOUT_MS = 10_000;
const TEAMS_SETTLE_POLL_MS = 500;

export async function validateLoggedIn(page: Page, platform: AuthPlatform): Promise<LoginStatus> {
  const checkUrl = ACCOUNT_URLS[platform];
  try {
    await page.goto(checkUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
  } catch { /* navigation may stall on heavy SPAs; fall through to URL/cookie read */ }
  await page.waitForTimeout(2500);

  let domSignedOut = false;
  if (platform === 'teams' && typeof (page as any).evaluate === 'function') {
    const deadline = Date.now() + TEAMS_SETTLE_TIMEOUT_MS;
    while (true) {
      if (SIGNIN_URL_MARKERS.teams.some((m) => page.url().includes(m))) break;
      const domState = await page.evaluate(TEAMS_DOM_STATE_PROBE).catch(() => 'loading');
      if (domState === 'signed_out') {
        domSignedOut = true;
        break;
      }
      if (domState === 'app_ready' || Date.now() >= deadline) break;
      await page.waitForTimeout(TEAMS_SETTLE_POLL_MS);
    }
  }

  const url = page.url();
  const signedOut = domSignedOut || SIGNIN_URL_MARKERS[platform].some((m) => url.includes(m));

  let cookies: Array<{ name: string; value: string; expires?: number }> = [];
  try { cookies = await page.context().cookies() as any; } catch { /* ignore */ }
  const nowSec = Date.now() / 1000;
  const hasAuthCookie = AUTH_COOKIES[platform].some((n) =>
    cookies.some((c) => c.name === n && !!c.value && (typeof c.expires !== 'number' || c.expires <= 0 || c.expires > nowSec)),
  );

  const loggedIn = !signedOut && hasAuthCookie;
  return {
    loggedIn,
    detail: `platform=${platform} url=${url} signedOut=${signedOut} domSignedOut=${domSignedOut} authCookie=${hasAuthCookie}`,
  };
}
