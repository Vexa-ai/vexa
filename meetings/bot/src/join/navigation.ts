/**
 * Where a meeting's browser may go, for every bot, as checks that need no browser.
 *
 * meeting-api holds the meeting URL to the meeting host rule before the spawn. A browser follows
 * redirects and resolves names again on its own, so the bot holds every navigation to the same rule:
 *
 *  - a top-level navigation (the page, or a popup) stays on the platform's domains, the meeting's own
 *    host or a host the operator listed;
 *  - any navigation, frames too, reaches a public address, unless the operator's allowance admits it;
 *  - any request to an internal IP literal or a deployment-only name is refused with no lookup.
 *
 * navigation-guard.ts enforces these checks in a real browser.
 */
import { AUTH_NAVIGATION_DOMAINS, hostAllowed } from '@vexa/remote-browser';
import {
  allowanceAdmitsHost, allowanceAdmitsIp, isBlockedHostname, isBlockedIp, literalAddress, parseAllowance,
  resolveHost, type OperatorAllowance, type Resolver,
} from '@vexa/transcribe-whisper';

/** The reason code a refused navigation's join failure starts with. */
export const MEETING_HOST_REFUSED = 'meeting_host_refused';

/** The domains a meeting's top-level navigations may reach, per platform (a domain also covers its
 *  subdomains): the meeting's platform and its own sign-in and launcher flows, nothing else. */
export const NAVIGATION_DOMAINS: Record<string, readonly string[]> = {
  google_meet: AUTH_NAVIGATION_DOMAINS.google,
  teams: AUTH_NAVIGATION_DOMAINS.teams,
  zoom: AUTH_NAVIGATION_DOMAINS.zoom,
  jitsi: ['meet.jit.si'],
};

/** Schemes a navigation may use without naming a host (blank frames, blobs, Chromium's own pages). */
const HOSTLESS_SCHEMES = new Set(['about:', 'data:', 'blob:', 'chrome-error:']);

export class MeetingHostRefused extends Error {
  constructor(message: string) { super(`${MEETING_HOST_REFUSED}: ${message}`); this.name = 'MeetingHostRefused'; }
}

export interface NavigationPolicy {
  platform: string;
  /** Platform domains plus the meeting's own host (lowercase). */
  domains: readonly string[];
  /** The meeting URL's host, when it is not on a platform domain (an organisation's own host). */
  customHost: string | null;
  allow: OperatorAllowance | null;
}

export type Verdict = { ok: true } | { ok: false; host: string; why: string };
const OK: Verdict = { ok: true };

/** The policy for one meeting: the platform's domains, the meeting URL's host and the operator's
 *  allowance (invocation.v1 `meetingHostAllow`). Throws MeetingHostRefused for a meeting URL the bot
 *  must not open at all (unparseable, not https). No meeting URL: the platform's domains only. */
export function meetingNavigationPolicy(platform: string, meetingUrl: string | null, allowEntries?: readonly string[]): NavigationPolicy {
  const platformDomains = NAVIGATION_DOMAINS[platform] ?? [];
  let host = '';
  if (meetingUrl) {
    let url: URL;
    try { url = new URL(meetingUrl); } catch { throw new MeetingHostRefused('the meeting URL does not parse'); }
    if (url.protocol !== 'https:') throw new MeetingHostRefused('the meeting URL is not https');
    host = hostOf(url);
  }
  const onPlatform = !host || hostAllowed(host, platformDomains);
  let allow: OperatorAllowance | null = null;
  if (allowEntries?.length) {
    try { allow = parseAllowance(allowEntries, 'meetingHostAllow'); } catch (e) {
      throw new MeetingHostRefused(String((e as Error).message));
    }
  }
  return {
    platform,
    domains: onPlatform ? [...platformDomains] : [...platformDomains, host],
    customHost: onPlatform ? null : host,
    allow,
  };
}

function hostOf(url: URL): string {
  return url.hostname.replace(/^\[|\]$/g, '').replace(/\.+$/, '').toLowerCase();
}

/** The checks that need no lookup: an internal literal or a deployment-only name is refused for any
 *  request; for a top-level navigation the host must also be on the policy's list. */
export function checkWithoutLookup(url: URL, policy: NavigationPolicy, topLevel: boolean): Verdict {
  if (HOSTLESS_SCHEMES.has(url.protocol) || (url.protocol !== 'http:' && url.protocol !== 'https:')) return OK;
  const host = hostOf(url);
  const listed = allowanceAdmitsHost(policy.allow, host);
  if (literalAddress(host)) {
    if (allowanceAdmitsIp(policy.allow, host)) return OK;
    if (isBlockedIp(host)) return { ok: false, host, why: 'an internal address' };
  } else if (isBlockedHostname(host) && !listed) {
    return { ok: false, host, why: 'a name that only reaches this deployment' };
  }
  if (topLevel && !listed && !hostAllowed(host, policy.domains) && !allowanceAdmitsIp(policy.allow, host)) {
    return { ok: false, host, why: `not a ${policy.platform} host` };
  }
  return OK;
}

/** A navigation's full check: the checks above, then every address the host resolves to must be
 *  public or admitted by the operator's allowance. A name that does not resolve is left to the
 *  browser (it fails to load on its own). */
export async function checkNavigation(url: URL, policy: NavigationPolicy, topLevel: boolean,
  resolver: Resolver = resolveHost): Promise<Verdict> {
  const first = checkWithoutLookup(url, policy, topLevel);
  if (!first.ok || (url.protocol !== 'http:' && url.protocol !== 'https:')) return first;
  const host = hostOf(url);
  if (literalAddress(host)) return OK;
  const ips = await resolver(host);
  const inside = ips.find((ip) => isBlockedIp(ip) && !allowanceAdmitsIp(policy.allow, ip, host));
  return inside ? { ok: false, host, why: `resolves to an internal address (${inside})` } : OK;
}

/** The Chromium flag that pins the meeting's own host (when it is not a platform domain) to the
 *  address checked here — or MeetingHostRefused when that host resolves inside. `[]` for a meeting
 *  on a platform domain, or a host that does not resolve (the browser then fails to load it). */
export async function pinMeetingHostArgs(policy: NavigationPolicy, resolver: Resolver = resolveHost): Promise<string[]> {
  const host = policy.customHost;
  if (!host || literalAddress(host)) return [];
  const verdict = await checkNavigation(new URL(`https://${host}/`), policy, true, resolver);
  if (!verdict.ok) throw new MeetingHostRefused(`the meeting host ${verdict.host} is ${verdict.why}`);
  const ips = await resolver(host);
  if (!ips.length) return [];
  const ip = ips.find((a) => !a.includes(':')) ?? ips[0];
  return [`--host-resolver-rules=MAP ${host} ${ip.includes(':') ? `[${ip}]` : ip}`];
}
