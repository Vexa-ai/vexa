/**
 * Where a signed-in browser may go.
 *
 * A browser on a stored session carries the platform account's cookies. Whatever page it loads as
 * a document runs with that session behind it. So it navigates (top level, popup or frame) only to
 * the platform's own domains; any other navigation is refused and logged. Subresources (scripts,
 * images, media, XHR) are not restricted: a subresource is not a page the session can be driven
 * through.
 *
 * Two layers, because request interception sees only the first request of a navigation: a
 * navigation request to an off-list host is aborted before it leaves; a navigation that a redirect
 * carries off the list is caught where it lands, and that frame is sent to about:blank.
 */
import type { BrowserContext, Frame, Page, Route } from 'playwright';
import type { AuthPlatform } from './types';

/** The domains a signed-in session's navigations may reach, per platform. A domain covers its subdomains. */
export const AUTH_NAVIGATION_DOMAINS: Record<AuthPlatform, readonly string[]> = {
  google: ["google.com", "youtube.com", "gstatic.com", "googleusercontent.com", "googleapis.com"],
  teams: ["microsoft.com", "cloud.microsoft", "microsoftonline.com", "microsoftonline-p.com", "live.com",
    "office.com", "office.net", "skype.com", "msauth.net", "msftauth.net"],
  zoom: ["zoom.us", "zoom.com", "zoomgov.com"],
};

/** Schemes a navigation may use without naming a host: blank frames, blobs, Chromium's own error pages. */
const HOSTLESS_SCHEMES = new Set(["about:", "data:", "blob:", "chrome-error:"]);

/** Whether `host` is one of `domains` or a subdomain of one (any case, trailing dot ignored). */
export function hostAllowed(host: string, domains: readonly string[]): boolean {
  const h = host.toLowerCase().replace(/\.$/, '');
  return domains.some((d) => h === d || h.endsWith(`.${d}`));
}

/** Thrown when a meeting URL is not on its platform's own hosts, or the platform has no stored session. */
export class MeetingHostRefused extends Error {
  constructor(message: string) { super(message); this.name = "MeetingHostRefused"; }
}

/**
 * The domains a signed-in browser may navigate to for this meeting: the platform's own, and
 * nothing the caller names. Throws MeetingHostRefused when the URL does not parse, is not https,
 * is not on a host of the platform, or the platform is null.
 */
export function authenticatedNavigationDomains(platform: AuthPlatform | null, meetingUrl: string | null): string[] {
  if (!platform) throw new MeetingHostRefused('an authenticated session is only for Google Meet, Teams or Zoom meetings');
  const domains = [...AUTH_NAVIGATION_DOMAINS[platform]];
  let url: URL;
  try { url = new URL(meetingUrl || ''); } catch {
    throw new MeetingHostRefused('the meeting URL does not parse');
  }
  if (url.protocol !== 'https:' || !hostAllowed(url.hostname, domains)) {
    throw new MeetingHostRefused(`the meeting host is not a ${platform} host: ${url.hostname}`);
  }
  return domains;
}

/** The same flags with Chromium's site isolation on: `--site-per-process` added, the flags and features that turn it off removed. */
export function withSiteIsolation(args: readonly string[]): string[] {
  const off = new Set(['IsolateOrigins', 'site-per-process']);
  const out: string[] = [];
  for (const arg of args) {
    if (arg === '--disable-site-isolation-trials' || arg === '--site-per-process') continue;
    if (arg.startsWith('--disable-features=')) {
      const kept = arg.slice('--disable-features='.length).split(',').filter((f) => f && !off.has(f));
      if (kept.length) out.push(`--disable-features=${kept.join(',')}`);
      continue;
    }
    out.push(arg);
  }
  out.push('--site-per-process');
  return out;
}

/** The same flags without `--incognito`, so the browser reads the profile's cookies. The input is not changed. */
export function withStoredSession(args: readonly string[]): string[] {
  return args.filter((a) => a !== '--incognito');
}

/** An operator's extra sign-in host as an exact DNS name, or null for a wildcard, an IP literal, a single label or localhost. */
export function extraHostEntry(raw: string): string | null {
  const e = raw.trim().toLowerCase().replace(/\.$/, '');
  if (e.includes('*')) return null;
  const name = e;
  if (!/^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/.test(name)) return null;
  if (/^[0-9.]+$/.test(name) || /\.[0-9]+$/.test(name)) return null;   // an IPv4 literal or a numeric TLD
  if (name === 'localhost' || name.endsWith('.localhost')) return null;
  return e;
}

/** Whether `host` is exactly one of the operator's extra entries. */
export function extraHostAllowed(host: string, extra: readonly string[]): boolean {
  const h = host.toLowerCase().replace(/\.$/, '');
  return extra.some((e) => h === e);
}

/** Whether a URL is off the list and must not be navigated to. Hostless schemes pass; an extra host passes over https only. */
export function offList(url: URL, domains: readonly string[], extra: readonly string[] = []): boolean {
  if (HOSTLESS_SCHEMES.has(url.protocol)) return false;
  if (url.protocol === 'https:' && extraHostAllowed(url.hostname, extra)) return false;
  return !hostAllowed(url.hostname, domains);
}

/**
 * Refuse every navigation of `context` (every page, popup and frame in it) to a host off
 * `domains` and `extra`, and log each refusal with the host. Requests to such hosts that are not
 * navigations go through untouched.
 */
export async function restrictNavigation(
  context: BrowserContext,
  domains: readonly string[],
  log: (line: string) => void = (line) => console.warn(line),
  extra: readonly string[] = [],
): Promise<void> {
  const hostOf = (url: string): string => { try { return new URL(url).hostname; } catch { return ''; } };
  await context.route((url) => offList(url, domains, extra), async (route: Route) => {
    const request = route.request();
    if (!request.isNavigationRequest()) return route.continue();
    log(`[remote-browser] refused a navigation off the authenticated session's hosts: ${hostOf(request.url())}`);
    return route.abort('blockedbyclient');
  });
  const guard = (page: Page) => page.on('framenavigated', (frame: Frame) => {
    let url: URL;
    try { url = new URL(frame.url()); } catch { return; }
    if (!offList(url, domains, extra)) return;
    log(`[remote-browser] a redirect carried a frame off the authenticated session's hosts: ${url.hostname}; blanked`);
    frame.goto('about:blank').catch(() => { /* the frame may be gone */ });
  });
  context.pages().forEach(guard);
  context.on('page', guard);
}
