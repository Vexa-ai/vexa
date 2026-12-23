/**
 * A person signs in once, in a browser they see over VNC, and the session is saved.
 *
 * The browser opens the platform's sign-in page and waits. Cookies are polled without navigating
 * away while the person types. When a session cookie appears, the sign-in is confirmed with
 * validateLoggedIn, optionally copied to a backup folder, and the browser is closed, which writes
 * the profile folder. That folder is the saved session.
 *
 * The person can type into the address bar, so the browser is confined before it opens anything:
 * every navigation off the platform's sign-in and account domains is aborted and logged, internal
 * services, `file://` and `chrome://` included. A company identity provider outside those domains
 * is refused too, unless the operator names it as an exact host, over https only.
 */
import { AuthPlatform, LoginStatus } from './types';
import { launchPersistentBrowser } from './browser';
import { getBrowserSessionArgs } from './args';
import { validateLoggedIn, AUTH_LOGIN_URLS } from './validate';
import { AUTH_NAVIGATION_DOMAINS, extraHostEntry, restrictNavigation } from './navigation';

/**
 * Where a sign-in browser may navigate: the platform's own domains, and for Zoom the Google and
 * Microsoft account hosts its "sign in with" buttons hand over to.
 */
export const SIGNIN_NAVIGATION_DOMAINS: Record<AuthPlatform, readonly string[]> = {
  google: AUTH_NAVIGATION_DOMAINS.google,
  teams: AUTH_NAVIGATION_DOMAINS.teams,
  zoom: [...AUTH_NAVIGATION_DOMAINS.zoom, "accounts.google.com", "login.microsoftonline.com", "login.live.com"],
};
import { saveSessionLocal } from './session/local-store';
import { cleanStaleLocks, ensureBrowserDataDir } from './session/profile-dir';
import { prepareSignInProfile } from './session/preferences';

/** How to run one sign-in. */
export interface ProvisionLoginOptions {
  platform: AuthPlatform;
  /** The profile folder the live session is written to. */
  profileDir: string;
  /** An optional folder that gets a durable copy of the session. */
  backupDir?: string;
  /** The page to open. Defaults to the platform's sign-in page. */
  loginUrl?: string;
  /** How often cookies are polled (default 3 s). */
  pollMs?: number;
  /** How long to wait for the person to finish (default 5 min). */
  timeoutMs?: number;
  /** Keep the browser open this long after the sign-in is detected, to look at it over VNC. */
  keepOpenMs?: number;
  /** Launch flags. Defaults to getBrowserSessionArgs(); pass a set without CDP_DEBUG_ARGS to expose only VNC. */
  args?: string[];
  /** The operator's extra sign-in hosts, such as a company identity provider: exact hosts, https only. */
  extraHosts?: readonly string[];
  /** The launcher. Defaults to launchPersistentBrowser; a test passes a stand-in. */
  launch?: typeof launchPersistentBrowser;
}

/**
 * Open a confined sign-in browser on `profileDir`, wait for the person to sign in, confirm it,
 * save the session and close. Answers signed out when the wait runs out.
 */
export async function provisionLogin(opts: ProvisionLoginOptions): Promise<LoginStatus> {
  const pollMs = opts.pollMs ?? 3000;
  const timeoutMs = opts.timeoutMs ?? 300_000;
  const loginUrl = opts.loginUrl ?? AUTH_LOGIN_URLS[opts.platform];

  ensureBrowserDataDir(opts.profileDir);
  cleanStaleLocks(opts.profileDir);
  prepareSignInProfile(opts.profileDir);   // no password manager / autofill where the person types a password

  const launch = opts.launch ?? launchPersistentBrowser;
  const { context, page } = await launch({ dataDir: opts.profileDir, args: opts.args ?? getBrowserSessionArgs() });
  const extra = (opts.extraHosts ?? []).map(extraHostEntry).filter((e): e is string => e !== null);
  await restrictNavigation(context, SIGNIN_NAVIGATION_DOMAINS[opts.platform], undefined, extra);
  console.log(`[remote-browser] login: opened ${loginUrl} — sign in via VNC (:6080). Waiting up to ${Math.round(timeoutMs / 1000)}s...`);
  try { await page.goto(loginUrl, { waitUntil: 'domcontentloaded', timeout: 30_000 }); } catch { /* keep polling regardless */ }

  // Detect login by the page LEAVING the sign-in / OAuth pages — a reliable,
  // non-disruptive signal — then confirm with validateLoggedIn. (Polling auth cookies
  // is unreliable: Zoom sets an anonymous _zm_ssid the instant the sign-in page loads,
  // which is NOT a logged-in signal and previously caused a false-positive early exit.)
  const onAuthPage = (u: string) =>
    !u || /about:blank|\/signin|\/login|accounts\.google\.com|login\.microsoftonline\.com|login\.live\.com/i.test(u);
  const deadline = Date.now() + timeoutMs;
  let status: LoginStatus = { loggedIn: false, detail: 'timed out waiting for sign-in' };
  while (Date.now() < deadline) {
    await page.waitForTimeout(pollMs);
    let u = ''; try { u = page.url(); } catch { /* navigating */ }
    if (onAuthPage(u)) continue;                            // still signing in — don't disturb the user
    status = await validateLoggedIn(page, opts.platform);   // left the login page — confirm for real
    if (status.loggedIn) break;
    // Off the login page but not yet confirmed (intermediate/redirect); validateLoggedIn
    // leaves us back on the sign-in page, so the next tick simply keeps waiting.
  }

  if (!status.loggedIn) {
    console.log(`[remote-browser] login: NOT CONFIRMED / timed out — ${status.detail}`);
    await context.close().catch(() => {});
    return status;
  }

  console.log('[remote-browser] login: confirmed logged in.');
  if (opts.backupDir) saveSessionLocal(opts.backupDir, opts.profileDir);
  if (opts.keepOpenMs) await page.waitForTimeout(opts.keepOpenMs);
  await context.close().catch(() => {}); // flush the persistent profile to disk
  console.log(`[remote-browser] login: SUCCESS — ${status.detail}`);
  return status;
}
