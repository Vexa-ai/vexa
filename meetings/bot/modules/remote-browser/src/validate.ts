/**
 * Is this browser signed in.
 *
 * Open the platform's account page, let it settle, and decide from two things that must agree:
 * the URL the page stays on is still the account page (not a sign-in page, a home page or a
 * single-sign-on hop), and a known session cookie has a value. The cookie is necessary, never
 * sufficient: a platform may set an anonymous one on its sign-in page.
 */
import type { Page } from 'playwright';
import { AuthPlatform, LoginStatus } from './types';
import { AUTH_NAVIGATION_DOMAINS, hostAllowed } from './navigation';

/** The account page opened to probe the sign-in. Only a signed-in browser stays on it. */
const ACCOUNT_URLS: Record<AuthPlatform, string> = {
  zoom: "https://zoom.us/profile",
  google: "https://myaccount.google.com/",
  teams: "https://teams.microsoft.com/",
};

/** A settled URL holding any of these is a sign-in page. */
const SIGNIN_URL_MARKERS: Record<AuthPlatform, string[]> = {
  zoom: ["/signin", "/login"],
  google: ["accounts.google.com/signin", "accounts.google.com/ServiceLogin", "/ServiceLogin"],
  teams: ["login.microsoftonline.com", "login.live.com", "/_#/login"],
};

/** Cookie names that a live session of the platform carries. */
export const AUTH_COOKIES: Record<AuthPlatform, string[]> = {
  zoom: ["_zm_ssid", "zm_aid"],
  google: ["SID", "__Secure-1PSID", "SAPISID"],
  teams: ["ESTSAUTHPERSISTENT", "ESTSAUTH", "ESTSAUTHLIGHT"],
};

/** Where a person is sent to sign in. */
export const AUTH_LOGIN_URLS: Record<AuthPlatform, string> = {
  zoom: "https://zoom.us/signin",
  google: "https://accounts.google.com/",
  teams: "https://teams.microsoft.com/",
};

/** How long the account page is given to settle, and how often its URL is read meanwhile. */
export const SETTLE_FIRST_MS = 2500;
export const SETTLE_STEP_MS = 1000;
/** A URL counts as settled only once this long has passed and it read the same twice in a row. */
export const SETTLE_MIN_MS = 5000;
export const SETTLE_BUDGET_MS = 10_000;

/**
 * The account pages a signed-in browser stays on, per platform: the probe URL, plus the page the
 * platform itself moves a signed-in user to.
 */
const ACCOUNT_PAGES: Record<AuthPlatform, readonly string[]> = {
  zoom: [ACCOUNT_URLS.zoom],
  google: [ACCOUNT_URLS.google],
  teams: [ACCOUNT_URLS.teams, "https://teams.cloud.microsoft/"],
};

/**
 * Pages on the account host that anyone may read. Google moves a signed-out browser that asks for an
 * account page there (/security becomes /intro/security), with its old cookies still in place.
 */
const SIGNED_OUT_PATHS: Partial<Record<AuthPlatform, readonly string[]>> = { google: ["/intro"] };

/** A URL as evidence may name it: host and path only. No query, no fragment, no credentials. */
export function urlEvidence(raw: string): { host: string; path: string } {
  try {
    const u = new URL(raw);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return { host: u.protocol.replace(/:$/, ''), path: '' };
    return { host: u.hostname.toLowerCase(), path: u.pathname };
  } catch { return { host: '', path: '' }; }
}

const underPath = (path: string, prefix: string): boolean => {
  const base = prefix.replace(/\/+$/, '');
  return base === '' || path === base || path.startsWith(`${base}/`);
};

/**
 * True when `url` is the platform's account page: its host is an account host or a sub-host of
 * one and one of the platform's own domains, its path is the account path or below it on a
 * segment boundary, and it is neither a sign-in page nor one the platform shows to signed-out visitors.
 */
export function onAccountPage(url: string, platform: AuthPlatform): boolean {
  let u: URL;
  try { u = new URL(url); } catch { return false; }
  if (u.protocol !== 'https:') return false;
  if (SIGNIN_URL_MARKERS[platform].some((m) => url.includes(m))) return false;
  if ((SIGNED_OUT_PATHS[platform] ?? []).some((path) => underPath(u.pathname, path))) return false;
  if (!hostAllowed(u.hostname, AUTH_NAVIGATION_DOMAINS[platform])) return false;
  const host = u.hostname.toLowerCase().replace(/\.$/, '');
  return ACCOUNT_PAGES[platform].some((page) => {
    const a = new URL(page);
    return (host === a.hostname || host.endsWith(`.${a.hostname}`)) && underPath(u.pathname, a.pathname);
  });
}

/**
 * Open the account page, wait for its URL to settle within a bounded time, and answer signed in
 * only when the settled URL is still the account page and a session cookie has a value. A page
 * that never settles is signed out. Changes nothing in the profile.
 */
export async function validateLoggedIn(page: Page, platform: AuthPlatform): Promise<LoginStatus> {
  const checkUrl = ACCOUNT_URLS[platform];
  try {
    await page.goto(checkUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
  } catch { /* navigation may stall on heavy SPAs; fall through to URL/cookie read */ }

  const read = (): string => { try { return page.url(); } catch { return ''; } };
  await page.waitForTimeout(SETTLE_FIRST_MS);
  let waited = SETTLE_FIRST_MS;
  let prev = read();
  let settled: string | null = null;
  while (waited < SETTLE_BUDGET_MS) {
    await page.waitForTimeout(SETTLE_STEP_MS);
    waited += SETTLE_STEP_MS;
    const cur = read();
    if (cur && cur === prev && waited >= SETTLE_MIN_MS) { settled = cur; break; }
    prev = cur;
  }

  const accountPage = settled !== null && onAccountPage(settled, platform);

  let cookies: Array<{ name: string; value: string }> = [];
  try { cookies = await page.context().cookies() as any; } catch { /* ignore */ }
  const hasAuthCookie = AUTH_COOKIES[platform].some((n) => cookies.some((c) => c.name === n && !!c.value));

  const { host, path } = urlEvidence(settled ?? prev);
  return {
    loggedIn: accountPage && hasAuthCookie,
    detail: `platform=${platform} host=${host || '-'} path=${path || '-'} settled=${settled !== null} accountPage=${accountPage} authCookie=${hasAuthCookie}`,
  };
}
