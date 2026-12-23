/**
 * joinMeeting: drive one page into one meeting and return once the bot is admitted, rejected or
 * timed out. It does not record or transcribe.
 *
 * A join that fails on a page rendered in another language is reported as a locale mismatch, never
 * as the host's decision: the English detectors cannot read that page.
 */
import { Page } from "playwright";
import { type JoinState, type Hooks, setHooks, setJoinPolicy, type BotConfig } from "./_host";
import { type Platform, resolvePlatform } from "./platforms";
import type { JoinPolicyInput } from "./policy";
import {
  type UiLocaleReading, checkUiLocale, uiLocaleMismatchOf, UiLocaleMismatchError,
} from "./shared/ui-locale";
import { AuthSessionError } from "./googlemeet/signed-in-lobby";
import { TeamsJoinRedirectError } from "./msteams/auth-redirect";
import { startDebugView } from "./shared/debug-view";
import { joinMicrosoftTeams } from "./msteams/join";
import { waitForTeamsMeetingAdmission } from "./msteams/admission";
import { joinZoomMeeting } from "./zoom/join";
import { waitForZoomMeetingAdmission } from "./zoom/admission";
import { joinJitsiMeeting } from "./jitsi/join";
import { waitForJitsiMeetingAdmission } from "./jitsi/admission";
import { joinNextcloudTalkMeeting } from "./nextcloudtalk/join";
import { waitForNextcloudTalkMeetingAdmission } from "./nextcloudtalk/admission";
import { joinTelemostMeeting } from "./telemost/join";
import { waitForTelemostMeetingAdmission } from "./telemost/admission";
import { googleKnockConfig, knockUntilGoogleAccepts } from "./googlemeet/refusal";
import { joinGoogleMeeting } from "./googlemeet/join";
import { waitForGoogleMeetingAdmission } from "./googlemeet/admission";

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

/**
 * Drive a meeting join to its admission verdict on the page you hand in.
 * Returns once admitted, rejected, or timed out. Does NOT record or transcribe.
 */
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

  if (opts.debug) {
    await startDebugView();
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
