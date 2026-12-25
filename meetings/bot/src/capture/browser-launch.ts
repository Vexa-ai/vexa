/**
 * Launches the browser the bot joins through, and closes it: its profile, its stored session, and where it may go.
 */
import {
  launchPersistentBrowser,
  syncBrowserDataFromS3,
  cleanStaleLocks,
  getAuthenticatedBrowserArgs,
  makeEphemeralProfileDir,
  removeProfileDir,
  restrictNavigation,
  withStoredSession,
  authenticatedNavigationDomains,
  withSiteIsolation,
  type AuthPlatform,
  type Page,
  type BrowserContext,
} from '@vexa/remote-browser';
import { getJoinBrowserArgs, describeZoomSignInCookies } from '@vexa/join';
import type { Invocation } from '../config/index.js';
import { wantsVideoCapture } from '../recording/video-recording.js';
import { shouldWriteBack, type SignInEvidence } from '../session/sign-in-evidence.js';
import { writeBackSession } from '../session/writeback.js';
import { restoreSession } from '../session/restore.js';
import { meetingNavigationPolicy, pinMeetingHostArgs } from '../join/navigation.js';
import { guardMeetingNavigation, type NavigationGuard } from '../join/navigation-guard.js';
import type { CaptureScript } from './capture-loader.js';
import { installPageScripts } from './page/install.js';

/** A handle to the live browser the bot drives. The composition root closes it on teardown. */
export interface BrowserSession {
  context: BrowserContext;
  page: Page;
  /** The meeting navigation guard (join/navigation.ts): its first top-level refusal, if any. */
  navigation: NavigationGuard;
  close(): Promise<void>;
}

/**
 * Launch the browser the bot joins through. Authenticated bots restore the persistent profile
 * first — from S3, or from meeting-api's `sessionRestoreUrl` for a saved bot account — so they join
 * as a signed-in user; guest bots launch a fresh persistent context.
 * Always uses getJoinBrowserArgs() (the join lane's canonical flag set) merged with the
 * remote-browser auth args, so the page the JoinDriver receives is configured identically to
 * what @vexa/join expects.  // L4 (VM): live-validated against a real meeting.
 */
/** The stored-session platform behind each meeting platform (Jitsi has none). */
const AUTH_PLATFORM: Partial<Record<Invocation['platform'], AuthPlatform>> = {
  google_meet: 'google',
  teams: 'teams',
  zoom: 'zoom',
};

export interface LaunchBrowserOptions {
  /** Whether this run got past sign-in (session/sign-in-evidence.ts shouldWriteBack). No evidence ⇒ no write-back. */
  signInEvidence?: () => SignInEvidence;
  /** The page capture script of this launch (capture-loader.ts). Absent: the image's file. */
  captureScript?: Promise<CaptureScript>;
}

/** One evidence line about a signed-in Zoom bot's named sign-in cookies (never a value), at `moment`. */
async function logZoomSignInCookies(inv: Invocation, context: BrowserContext, moment: string): Promise<void> {
  if (!inv.authenticated || inv.platform !== 'zoom') return;
  try {
    console.log(`[bot] zoom sign-in cookies ${moment}: ${describeZoomSignInCookies(await context.cookies())}`);
  } catch (e) {
    console.log(`[bot] zoom sign-in cookies ${moment}: unavailable (${String((e as Error)?.name || 'error')})`);
  }
}


export async function launchBrowser(inv: Invocation, opts: LaunchBrowserOptions = {}): Promise<BrowserSession> {
  // Every bot gets its OWN profile dir — concurrent bots sharing one dir die on Chromium's
  // SingletonLock (#478: joining → failed <1s, "Opening in existing browser session").
  // Authenticated: restore the stored session into this bot's dir before launch (index.ts:2313–2347),
  // with the deployment's read-only userdata key — the session profile only (SESSION_PROFILE).
  // The folder is made once the meeting host has passed its checks, and removed on any failure
  // after that, so a launch that does not return a session leaves no folder and no browser.
  const s3Config = {
    userdataS3Path: inv.userdataS3Path,
    s3Endpoint: inv.s3Endpoint,
    s3Bucket: inv.s3Bucket,
    s3AccessKey: inv.s3AccessKey,
    s3SecretKey: inv.s3SecretKey,
  };
  // An authenticated browser carries the deployment's stored session: it navigates only to the
  // platform's own domains, and the meeting host must be one of them (checked before the stored
  // session is restored — a host outside them refuses the launch). Its sites are isolated from each other
  // (--site-per-process). A guest browser is neither (a Jitsi meeting may be on any host).
  const authDomains = inv.authenticated
    ? authenticatedNavigationDomains(AUTH_PLATFORM[inv.platform] ?? null, inv.meetingUrl)
    : null;
  // Every browser — guest or signed in — navigates only to the meeting platform's hosts and the
  // meeting's own host, and only to public (or operator-listed) addresses. A meeting on a host of the
  // organisation's choosing (Jitsi, a Zoom front door) is resolved and checked here, before launch,
  // and Chromium is pinned to the checked address. A refusal fails the launch with a
  // `meeting_host_refused` reason (the composition root drives it to a clean terminal failed).
  const navigationPolicy = meetingNavigationPolicy(inv.platform, inv.meetingUrl ?? null, inv.meetingHostAllow);
  const pinArgs = await pinMeetingHostArgs(navigationPolicy);
  const dataDir = makeEphemeralProfileDir();
  if (inv.authenticated && (inv.sessionRestoreUrl || inv.userdataS3Path)) {
    // Fail-loud restore: an unreachable/misconfigured store, or a refused/off-contract answer from
    // meeting-api, surfaces as a typed SessionSyncError naming the session-restore step (the
    // composition root drives it to a clean terminal failed) — an authenticated bot never silently
    // proceeds to join signed-out on a failed restore. A saved bot account's profile comes over HTTP
    // (sessionRestoreUrl, session/restore.ts) and is the whole profile: the store is not mixed in.
    try {
      if (inv.sessionRestoreUrl) await restoreSession(inv, dataDir);
      else syncBrowserDataFromS3(s3Config, dataDir);
    } catch (e) {
      removeProfileDir(dataDir);
      throw e;
    }
    cleanStaleLocks(dataDir);
  }

  // getAuthenticatedBrowserArgs() is the minimal clean set remote-browser uses for signed-in
  // joins; getJoinBrowserArgs() adds the fake-device / autoplay flags the join lane needs. The
  // join args win on conflict (later wins in Chromium arg parsing).
  // The join flags include --incognito (right for a guest: nothing of one meeting reaches the
  // next). A signed-in bot runs on its restored profile, which an incognito window never reads.
  const joinArgs = inv.authenticated ? withStoredSession(getJoinBrowserArgs()) : getJoinBrowserArgs();
  const baseArgs = [...getAuthenticatedBrowserArgs(), ...joinArgs];
  const args = [
    ...(authDomains ? withSiteIsolation(baseArgs) : baseArgs), ...pinArgs,
    // The meeting fills the display when the display is what is recorded.
    ...(wantsVideoCapture(inv) ? ['--window-position=0,0', '--window-size=1920,1080', '--start-fullscreen'] : []),
  ];
  let launched: { context: BrowserContext; page: Page } | undefined;
  let navigation: NavigationGuard;
  try {
    launched = await launchPersistentBrowser({ dataDir, args, ownSignals: true });   // signals.ts leaves first
    // What the stored profile gives Chromium, before any navigation (the launch only blanked its page).
    await logZoomSignInCookies(inv, launched.context, 'at launch (restored profile, before navigation)');
    navigation = await guardMeetingNavigation(launched.context, navigationPolicy);

    // ...and its navigations are held to those domains from before the first one.
    if (inv.authenticated) {
      await restrictNavigation(launched.context, authDomains ?? []);
    }

    await installPageScripts(launched.context, launched.page, inv, opts.captureScript);
  } catch (e) {
    await launched?.context.close().catch(() => { /* best-effort */ });
    removeProfileDir(dataDir);
    throw e;
  }
  const { context, page } = launched;

  return {
    context,
    page,
    navigation,
    async close() {
      const writeBackWanted = inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl);
      // What a write-back would save, read while the context is still open.
      if (writeBackWanted) await logZoomSignInCookies(inv, context, 'before write-back');
      await context.close().catch(() => { /* best-effort */ });
      // Write-back on clean teardown (#725): Google rotates session cookies during use, so the
      // durable copy is refreshed from the LIVE profile dir after the context flushes — the next
      // spawn restores the freshest state instead of a decaying snapshot. The bot's userdata key is
      // read-only: the session profile goes to meeting-api at the invocation's sessionWritebackUrl
      // (MeetingToken), which stores only SESSION_PROFILE paths and only from the live authenticated
      // session; no URL in the invocation, no write-back. Clean teardown only: a
      // SIGKILL never reaches close(), so a hard-killed meeting keeps the last durable copy.
      // Failures are attributed warnings, one bounded attempt — teardown never hangs on it.
      // Only a bot that got past sign-in writes back (lobby reached or admitted): one that sat on the
      // sign-in page holds a signed-out cookie set and would overwrite the account's good one.
      if (inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl)
        && !shouldWriteBack(inv.authenticated, opts.signInEvidence?.() ?? { lobbyReached: false, admitted: false })) {
        console.log('[bot] session write-back withheld: this run never got past sign-in (no lobby, no admission)');
      } else if (inv.authenticated && (inv.userdataS3Path || inv.sessionRestoreUrl)) {
        try {
          const r = await writeBackSession(inv, dataDir);
          console.log(r.skipped
            ? `[bot] session write-back skipped: ${r.skipped}`
            : `[bot] session write-back: ${r.sent} session file(s) accepted by meeting-api`);
        } catch (e) {
          console.error(`[bot] session write-back failed (durable copy stays at last restore): ${String(e)}`);
        }
      }
      removeProfileDir(dataDir);   // per-bot dir — leaking one per bot fills the disk in vexa-lite
    },
  };
}
