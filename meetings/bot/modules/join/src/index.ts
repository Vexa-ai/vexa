/**
 * @vexa/join — the isolated meeting joining layer (Google Meet + MS Teams + Zoom web client + Jitsi Meet
 * + Nextcloud Talk + Yandex Telemost).
 *
 * Public surface. Everything below imports only from within this package
 * (verify with `npm run check:isolation`). The embedder supplies a Page and
 * observes state through hooks; recording, transcription, Redis, and the
 * meeting-api callbacks all live OUTSIDE this boundary.
 */
import type { Page } from "playwright";
import { joinGoogleMeeting } from "./googlemeet/join";
import { waitForGoogleMeetingAdmission, checkForGoogleAdmissionSilent } from "./googlemeet/admission";
import { knockUntilGoogleAccepts, googleKnockConfig } from "./googlemeet/refusal";
import { prepareForRecording, leaveGoogleMeet } from "./googlemeet/leave";
import { startGoogleRemovalMonitor } from "./googlemeet/removal";
import { joinMicrosoftTeams } from "./msteams/join";
import { waitForTeamsMeetingAdmission, checkForTeamsAdmissionSilent } from "./msteams/admission";
import { prepareForRecording as prepareForTeamsRecording, leaveMicrosoftTeams } from "./msteams/leave";
import { startTeamsRemovalMonitor } from "./msteams/removal";
import { isZoomHost } from "./zoom/hosts";
import { joinZoomMeeting, buildZoomWebClientUrl } from "./zoom/join";
import { waitForZoomMeetingAdmission, checkForZoomAdmissionSilent } from "./zoom/admission";
import { leaveZoomMeeting, dismissZoomPopups } from "./zoom/leave";
import { startZoomRemovalMonitor } from "./zoom/removal";
import { stopZoomIncomingVideo, incomingVideoStep, ZOOM_INCOMING_VIDEO_SELECTORS } from "./zoom/incoming-video";
export type { IncomingVideoOutcome, IncomingVideoStep, IncomingVideoSelectors, StopIncomingVideoOptions } from "./zoom/incoming-video";
import { joinJitsiMeeting, buildJitsiMeetingUrl } from "./jitsi/join";
import { waitForJitsiMeetingAdmission, checkForJitsiAdmissionSilent } from "./jitsi/admission";
import { leaveJitsiMeeting } from "./jitsi/leave";
import { startJitsiRemovalMonitor } from "./jitsi/removal";
import { joinNextcloudTalkMeeting } from "./nextcloudtalk/join";
import { waitForNextcloudTalkMeetingAdmission } from "./nextcloudtalk/admission";
import { leaveNextcloudTalkMeeting } from "./nextcloudtalk/leave";
import { startNextcloudTalkRemovalMonitor } from "./nextcloudtalk/removal";
import { talkTileSelector, talkTileNameSelector } from "./nextcloudtalk/selectors";
import { joinTelemostMeeting, buildTelemostMeetingUrl, isTelemostHost } from "./telemost/join";
import { waitForTelemostMeetingAdmission, checkForTelemostAdmissionSilent, callFrame as telemostCallFrame } from "./telemost/admission";
import { leaveTelemostMeeting } from "./telemost/leave";
import { startTelemostRemovalMonitor } from "./telemost/removal";
import { startDebugView } from "./shared/escalation";
import { setHooks, setJoinPolicy, joinPolicy, type BotConfig, type Hooks, type JoinState } from "./_host";
import { DEFAULT_JOIN_POLICY, normalizeJoinPolicy, type JoinPolicy, type JoinPolicyInput } from "./policy";
import { JOIN_BROWSER_ARGS, getJoinBrowserArgs, getDisplayFillBrowserArgs } from "./browser-args";
import { AuthSessionError } from "./googlemeet/join";
import { TeamsJoinRedirectError } from "./msteams/auth-redirect";
import {
  UiLocaleMismatchError, checkUiLocale, uiLocaleMismatchOf, type UiLocaleReading,
} from "./shared/ui-locale";
import { redactMeetingUrl } from "./shared/url-redaction";
import { googleMicButtonSelectors } from "./googlemeet/selectors";
import { teamsMicButtonSelectors } from "./msteams/selectors";
import { jitsiMicButtonSelectors } from "./jitsi/selectors";

export type { BotConfig, Hooks, JoinState, JoinPolicy, JoinPolicyInput };
export { startDebugView, setHooks };
// join_policy (policy.ts): every retry, wait and timeout of this module, handed in per launch.
export { DEFAULT_JOIN_POLICY, normalizeJoinPolicy, setJoinPolicy, joinPolicy };

/**
 * The surface an embedder may rely on, versioned. A hot join bundle (bot-hot.v1, published by
 * meetings/bot/scripts/bot-hot.ts) is signed with this number, and the bot loads a bundle only when it is
 * the one it was built against — a bundle with a different surface falls back to the baked-in module.
 * Bump it when an export the bot uses changes shape or goes away, or when an older bundle would take
 * joining behaviour away that this image has.
 * 2: Vexa 1.0. A bundle made from the join code before it (1) is refused, and the bot runs its own.
 */
// Older bundles can start a display server when admission is delayed.
// Keep the embedded admission handler when a launch requests one of them.
export const JOIN_API_VERSION = 2;
/** Set by the bundle build (esbuild define); "baked" when this module is the one inside the image. */
declare const __JOIN_BUNDLE_VERSION__: string | undefined;
export const JOIN_BUNDLE_VERSION: string =
  typeof __JOIN_BUNDLE_VERSION__ === "string" ? __JOIN_BUNDLE_VERSION__ : "baked";
// Canonical browser launch args — the vexa-bot service and the debug harness both
// build on this ONE set (browser-args.ts), so join↔bot flags never drift.
export { JOIN_BROWSER_ARGS, getJoinBrowserArgs, getDisplayFillBrowserArgs };

export type Platform = "google_meet" | "teams" | "zoom" | "jitsi" | "nextcloud_talk" | "telemost";

export interface JoinResult {
  admitted: boolean;
  state: JoinState;
}

export interface JoinOptions {
  meetingUrl: string;
  /** which platform's join flow to run; default: inferred from meetingUrl */
  platform?: Platform;
  botName?: string;
  /** meeting passcode — filled into zoom's passcode screen / jitsi's room-password prompt */
  passcode?: string;
  /** Jitsi hosts, besides the meeting's own, meet.jit.si and 8x8.vc, whose embedded room may be
   *  given the passcode: exact host names (other entries are ignored) */
  jitsiHosts?: readonly string[];
  /** force "humanized" (X11) or "synthetic" (CDP) input; default: humanized for gmeet */
  uiInteractionMode?: "humanized" | "synthetic";
  /** join as a signed-in user — caller hands in a persistent, logged-in context
   *  (e.g. from @vexa/remote-browser); the brick skips guest name-entry. */
  authenticated?: boolean;
  waitingRoomTimeoutMs?: number;
  /** Google Meet: click "Join now" on "This video call is being transcribed / recorded". Where the
   *  meeting requires consent that click gives it, so it is the operator's choice; default: no click. */
  acceptRecordingNotice?: boolean;
  /** turn on the live debug view (VNC pixels on Linux, CDP control anywhere) */
  debug?: boolean;
  /** this launch's join_policy (any subset; merged over DEFAULT_JOIN_POLICY, out-of-bounds fields
   *  keep their default and are logged). Absent: the defaults. */
  joinPolicy?: JoinPolicyInput;
  hooks?: Partial<Hooks>;
}

/** Infer the platform from the meeting URL. Throws on an unrecognized host. */
export function resolvePlatform(meetingUrl: string): Platform {
  // Zoom's own hosts only (zoom/hosts.ts) — white-label portals (LFX etc.) can't be
  // inferred from the URL; the embedder passes platform: "zoom" explicitly.
  // Same rule for Jitsi: only the canonical public deployments are inferable —
  // a self-hosted Jitsi lives on an arbitrary host, so the embedder passes
  // platform: "jitsi" explicitly.
  try {
    const host = new URL(meetingUrl).hostname;
    if (host === "meet.google.com") return "google_meet";
    if (host === "teams.microsoft.com" || host.endsWith(".teams.microsoft.com") || host === "teams.live.com") return "teams";
    if (isZoomHost(host)) return "zoom";
    if (host === "meet.jit.si" || host === "8x8.vc" || host.endsWith(".8x8.vc")) return "jitsi";
    if (isTelemostHost(host)) return "telemost";
  } catch { /* fall through to throw below */ }
  throw new Error(`Cannot infer platform from meeting URL: ${redactMeetingUrl(meetingUrl)}`);
}

/**
 * Drive a meeting join to its admission verdict on the page you hand in.
 * Returns once admitted, rejected, or timed out. Does NOT record or transcribe.
 */
/** Default bot name, reads env at call time so tests and the server-side proxy observe it when set. */
export function defaultBotName(): string {
  return process.env.DEFAULT_BOT_NAME?.trim() || "Vexa Join Layer";
}

/** The page's language at the moment the join reached its verdict: a fresh reading, or the
 *  mismatch recorded when the page loaded. */
async function uiLocaleMismatchAtVerdict(page: Page, platform: string): Promise<UiLocaleReading | null> {
  await checkUiLocale(page, platform, "join verdict");
  return uiLocaleMismatchOf(page);
}

/**
 * A join that failed on a page rendered in another language is reported as `ui_locale_mismatch`:
 * the English detectors' verdict on that page (a timeout, a "rejection", a missing button) is not
 * trusted. Failures read from the URL, not the page copy (a signed-out profile, a Teams sign-in
 * redirect), keep their own type.
 */
async function uiLocaleVerdict(page: Page, platform: string, e: unknown): Promise<unknown> {
  if (e instanceof UiLocaleMismatchError || e instanceof AuthSessionError || e instanceof TeamsJoinRedirectError) return e;
  try {
    const mismatch = await uiLocaleMismatchAtVerdict(page, platform);
    if (mismatch) return new UiLocaleMismatchError(platform, mismatch, e instanceof Error ? e.message : String(e));
  } catch { /* the original failure stands */ }
  return e;
}

export async function joinMeeting(page: Page, opts: JoinOptions): Promise<JoinResult> {
  if (opts.hooks) setHooks(opts.hooks);
  setJoinPolicy(opts.joinPolicy);

  const platform = opts.platform ?? resolvePlatform(opts.meetingUrl);
  const botConfig: BotConfig = {
    platform,
    botName: opts.botName ?? defaultBotName(),
    passcode: opts.passcode,
    jitsiHosts: opts.jitsiHosts,
    authenticated: opts.authenticated,
    uiInteractionMode: opts.uiInteractionMode,
    acceptRecordingNotice: opts.acceptRecordingNotice,
    automaticLeave: { waitingRoomTimeout: opts.waitingRoomTimeoutMs ?? 180_000 },
  };

  let debugInfo;
  if (opts.debug) {
    debugInfo = await startDebugView();
    setHooks({}); // ensure default state-logger is installed if none supplied
  }

  let admitted: boolean;
  try {
    if (platform === "teams") {
      await joinMicrosoftTeams(page, opts.meetingUrl, botConfig.botName!, botConfig);
      admitted = await waitForTeamsMeetingAdmission(
        page, botConfig.automaticLeave!.waitingRoomTimeout, botConfig,
      );
    } else if (platform === "zoom") {
      await joinZoomMeeting(page, opts.meetingUrl, botConfig.botName!, botConfig);
      admitted = await waitForZoomMeetingAdmission(
        page, botConfig.automaticLeave!.waitingRoomTimeout, botConfig,
      );
    } else if (platform === "jitsi") {
      await joinJitsiMeeting(page, opts.meetingUrl, botConfig.botName!, botConfig);
      admitted = await waitForJitsiMeetingAdmission(
        page, botConfig.automaticLeave!.waitingRoomTimeout, botConfig,
      );
    } else if (platform === "nextcloud_talk") {
      await joinNextcloudTalkMeeting(page, opts.meetingUrl, botConfig.botName!, botConfig);
      admitted = await waitForNextcloudTalkMeetingAdmission(
        page, botConfig.automaticLeave!.waitingRoomTimeout, botConfig,
      );
    } else if (platform === "telemost") {
      await joinTelemostMeeting(page, opts.meetingUrl, botConfig.botName!, botConfig);
      admitted = await waitForTelemostMeetingAdmission(
        page, botConfig.automaticLeave!.waitingRoomTimeout, botConfig,
      );
    } else if (platform === "google_meet") {
      // Meet can refuse a knock outright ("You can't join this video call"); that refusal is
      // flaky, so knock again within the same lobby budget, waiting longer each time and, for an
      // anonymous bot, as a fresh guest (googlemeet/refusal.ts).
      const knock = googleKnockConfig();
      admitted = await knockUntilGoogleAccepts(page, botConfig.automaticLeave!.waitingRoomTimeout!, async (remainingMs) => {
        await joinGoogleMeeting(page, opts.meetingUrl, botConfig.botName!, botConfig);
        return waitForGoogleMeetingAdmission(page, remainingMs, botConfig);
      }, Date.now, { freshen: !botConfig.authenticated && knock.wipe, backoffMs: knock.backoffMs, maxKnocks: knock.maxKnocks, maxRequests: knock.maxRequests });
    } else {
      // Explicit refusal, never a fallthrough: an unknown platform used to silently run the GOOGLE
      // MEET join flow against whatever URL it was handed — the wrong flow on the wrong site, failing
      // minutes later with misattributed selector errors instead of naming the real problem here.
      throw new Error(
        `Unsupported platform '${platform}' — this join layer drives google_meet, teams, zoom, jitsi, nextcloud_talk, telemost`,
      );
    }
  } catch (e) {
    throw await uiLocaleVerdict(page, platform, e);
  }
  if (!admitted) {
    const mismatch = await uiLocaleMismatchAtVerdict(page, platform);
    if (mismatch) {
      throw new UiLocaleMismatchError(platform, mismatch, "the join ended without admission (awaiting_admission)");
    }
  }

  return { admitted: !!admitted, state: admitted ? "admitted" : "awaiting_admission" };
}

export { joinGoogleMeeting, waitForGoogleMeetingAdmission, checkForGoogleAdmissionSilent, prepareForRecording, leaveGoogleMeet, startGoogleRemovalMonitor };
// AdmissionError carries a TYPED `outcome` (denial / lobby_timeout / join_failure / auth_session_missing / meeting_not_found).
// It is THROWN by the join/admission path; the JoinDriver adapter catches it and maps the outcome → a
// JoinOutcome so a host DENIAL is recorded as a permanent `rejected` — and a signed-out profile
// (AuthSessionError, an AdmissionError subclass) as the permanent `auth_session_missing` — never
// collapsed into a transient (retried) `join_failure` (G1).
export { AdmissionError } from "./shared/admission";
// Meet refusing the knock itself ("You can't join this video call") — a typed `denial` whose message
// starts with GOOGLE_JOIN_REFUSED, after join_policy google_meet.maxKnocks knocks (googlemeet/refusal.ts).
export { GoogleJoinRefusedError, GoogleKnockExpiredError, GOOGLE_JOIN_REFUSED, GOOGLE_GUEST_BLOCKED, googleKnockConfig } from "./googlemeet/refusal";
export type { AdmissionOutcome } from "./shared/admission";
export { AuthSessionError };
// The English pin and its check (shared/ui-locale.ts): a meeting page rendered in another language
// ends a non-admitted join as `UiLocaleMismatchError` (reason code `ui_locale_mismatch`).
export {
  PINNED_UI_LOCALE, UI_LOCALE_MISMATCH, UiLocaleMismatchError, classifyUiLanguage, checkUiLocale,
} from "./shared/ui-locale";
export type { UiLocaleReading } from "./shared/ui-locale";
export { joinMicrosoftTeams, waitForTeamsMeetingAdmission, checkForTeamsAdmissionSilent, prepareForTeamsRecording, leaveMicrosoftTeams, startTeamsRemovalMonitor };
// The Teams anonymous-join origin guard. A meetup-join redirected to the Microsoft sign-in host
// terminates the join THERE with `TeamsJoinRedirectError` — deliberately not an AdmissionError, so
// the orchestrator's join catch carries its `reasonCode` into the terminal event's reason text
// instead of the sealed enum flattening it into a nameless admission timeout. See auth-redirect.ts.
export {
  TeamsJoinRedirectError, TEAMS_AUTH_REDIRECT, TEAMS_OFF_MEETING_ORIGIN,
  isMicrosoftLoginUrl, isTeamsMeetingUrl,
} from "./msteams/auth-redirect";
export type { TeamsJoinRedirectReason } from "./msteams/auth-redirect";
// The Teams pre-join gate (#1780): a "Join now" button Teams keeps disabled (an invalid display
// name) terminates the join with `TeamsPreJoinBlockedError` — same not-an-AdmissionError idiom, so
// `teams_prejoin_blocked` and Teams' own validation text reach the terminal event's reason text.
export {
  TeamsPreJoinBlockedError, TEAMS_PREJOIN_BLOCKED, teamsDisplayNameDisallowedChars,
} from "./msteams/prejoin-blocked";
export { joinZoomMeeting, buildZoomWebClientUrl, waitForZoomMeetingAdmission, checkForZoomAdmissionSilent, leaveZoomMeeting, dismissZoomPopups, startZoomRemovalMonitor };
export { stopZoomIncomingVideo, incomingVideoStep, ZOOM_INCOMING_VIDEO_SELECTORS };
// Evidence about a Zoom sign-in from the cookie jar — named sign-in cookies, lifetimes, flags; never a value.
export { describeZoomSignInCookies, ZOOM_SIGNIN_COOKIE_NAMES } from "./zoom/session-diagnostic";
export type { JarCookie } from "./zoom/session-diagnostic";
export { joinJitsiMeeting, buildJitsiMeetingUrl, waitForJitsiMeetingAdmission, checkForJitsiAdmissionSilent, leaveJitsiMeeting, startJitsiRemovalMonitor };
export { askFrame, framesOf, resolveConferenceFrame } from "./jitsi/frame";
export { joinNextcloudTalkMeeting, waitForNextcloudTalkMeetingAdmission, leaveNextcloudTalkMeeting, startNextcloudTalkRemovalMonitor };
// The capture bridge names per-track channels from these tiles.
export { talkTileSelector, talkTileNameSelector };
export { joinTelemostMeeting, buildTelemostMeetingUrl, isTelemostHost, waitForTelemostMeetingAdmission, checkForTelemostAdmissionSilent, leaveTelemostMeeting, startTelemostRemovalMonitor };
// The frame Telemost renders the call in (a same-origin iframe inside the messenger shell) — where
// an embedder's page-side capture must run for this platform.
export { telemostCallFrame };

/** The in-meeting microphone control's selectors on `platform` (#1866), for a voice bot that READS
 *  the mic's state before it clicks it. Zoom has none on purpose: its join leaves a voice bot's mic
 *  on (Zoom grants audio only then) and the bot does not touch it. */
export function micButtonSelectors(platform: string): string[] {
  if (platform === "google_meet") return [...googleMicButtonSelectors];
  if (platform === "teams") return [...teamsMicButtonSelectors];
  if (platform === "jitsi") return [...jitsiMicButtonSelectors];
  return [];
}
