/**
 * `VEXA_BROWSER_SESSION`: what a browser-session workload is asked to do, parsed and checked.
 *
 * Every field the mode needs is required. A refusal names the field and never echoes a value: the
 * document holds a token and a password.
 */
import type { AuthPlatform } from '@vexa/remote-browser';

export type BrowserSessionPlatform = 'google' | 'microsoft' | 'zoom';

export interface BrowserSessionConfig {
  mode: 'signin' | 'verify';
  /** 32 lowercase hex characters */
  session_id: string;
  platform: BrowserSessionPlatform;
  /** the Bearer token for every call back to meeting-api */
  token: string;
  /** a positive integer of at most two hours */
  timeout_ms: number;
  /** signin: the live view's password, 6..128 printable characters */
  vnc_password?: string;
  /** signin: where the signed-in profile is PUT */
  save_url?: string;
  /** signin: the operator's extra sign-in hosts (a company identity provider), already checked by meeting-api; at most 32 */
  extra_hosts?: string[];
  /** verify: where the saved profile is fetched from */
  restore_url?: string;
  /** verify: where `{logged_in, detail}` is POSTed */
  result_url?: string;
}

/** The session-profile platform behind each bot-account platform. */
export const AUTH_PLATFORM_OF: Record<BrowserSessionPlatform, AuthPlatform> = {
  google: 'google',
  microsoft: 'teams',
  zoom: 'zoom',
};

const HEX32 = /^[a-f0-9]{32}$/;
const CONTROL = /[\u0000-\u001f\u007f]/;
const MAX_TIMEOUT_MS = 2 * 60 * 60 * 1000;

/**
 * `VEXA_BROWSER_SESSION` is missing, not JSON, or off its shape. Every message starts
 * `VEXA_BROWSER_SESSION: ` and is one of:
 *
 *   missing or empty | not valid JSON | not an object
 *   mode must be "signin" or "verify"
 *   session_id must be 32 lowercase hex
 *   platform must be google, microsoft or zoom
 *   token is required
 *   timeout_ms must be a positive integer of at most 7200000
 *   vnc_password is required in signin mode (6..128 printable characters)
 *   save_url is required in signin mode (an http(s) URL)
 *   extra_hosts must be a list of at most 32 host names
 *   restore_url is required in verify mode (an http(s) URL)
 *   result_url is required in verify mode (an http(s) URL)
 */
export class BrowserSessionConfigError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'BrowserSessionConfigError';
  }
}

/** Parse and check the document. Throws BrowserSessionConfigError; fields of the other mode are not kept. */
export function parseBrowserSession(raw: string | undefined): BrowserSessionConfig {
  const bad = (m: string): never => { throw new BrowserSessionConfigError(`VEXA_BROWSER_SESSION: ${m}`); };
  if (!raw || !raw.trim()) bad('missing or empty');
  let d: any;
  try { d = JSON.parse(raw as string); } catch { bad('not valid JSON'); }
  if (!d || typeof d !== 'object' || Array.isArray(d)) bad('not an object');
  if (d.mode !== 'signin' && d.mode !== 'verify') bad('mode must be "signin" or "verify"');
  if (typeof d.session_id !== 'string' || !HEX32.test(d.session_id)) bad('session_id must be 32 lowercase hex');
  if (!Object.prototype.hasOwnProperty.call(AUTH_PLATFORM_OF, d.platform)) bad('platform must be google, microsoft or zoom');
  if (typeof d.token !== 'string' || !d.token || CONTROL.test(d.token)) bad('token is required');
  if (!Number.isInteger(d.timeout_ms) || d.timeout_ms <= 0 || d.timeout_ms > MAX_TIMEOUT_MS) {
    bad(`timeout_ms must be a positive integer of at most ${MAX_TIMEOUT_MS}`);
  }
  const cfg: BrowserSessionConfig = {
    mode: d.mode, session_id: d.session_id, platform: d.platform, token: d.token, timeout_ms: d.timeout_ms,
  };
  if (d.mode === 'signin') {
    if (typeof d.vnc_password !== 'string' || d.vnc_password.length < 6 || d.vnc_password.length > 128 || CONTROL.test(d.vnc_password)) {
      bad('vnc_password is required in signin mode (6..128 printable characters)');
    }
    if (!isHttpUrl(d.save_url)) bad('save_url is required in signin mode (an http(s) URL)');
    cfg.vnc_password = d.vnc_password;
    cfg.save_url = d.save_url;
    if (d.extra_hosts !== undefined) {
      if (!Array.isArray(d.extra_hosts) || d.extra_hosts.length > 32
        || !d.extra_hosts.every((h: unknown) => typeof h === 'string' && h.length > 0 && h.length <= 253 && !CONTROL.test(h))) {
        bad('extra_hosts must be a list of at most 32 host names');
      }
      cfg.extra_hosts = d.extra_hosts;
    }
  } else {
    if (!isHttpUrl(d.restore_url)) bad('restore_url is required in verify mode (an http(s) URL)');
    if (!isHttpUrl(d.result_url)) bad('result_url is required in verify mode (an http(s) URL)');
    cfg.restore_url = d.restore_url;
    cfg.result_url = d.result_url;
  }
  return cfg;
}


function isHttpUrl(v: unknown): v is string {
  if (typeof v !== 'string' || !v) return false;
  try { const u = new URL(v); return u.protocol === 'http:' || u.protocol === 'https:'; } catch { return false; }
}
