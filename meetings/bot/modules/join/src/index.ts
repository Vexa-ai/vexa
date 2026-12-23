/**
 * @vexa/join: the public surface. Everything an embedder may import is named here and nowhere else.
 *
 * The module drives a browser page into a meeting and reports the admission verdict. It never
 * records, transcribes or calls a service; the embedder watches through hooks (_host.ts).
 */
import { googleMicButtonSelectors } from "./googlemeet/selectors";
import { teamsMicButtonSelectors } from "./msteams/selectors";
import { jitsiMicButtonSelectors } from "./jitsi/selectors";

// The one call most embedders need.
export { joinMeeting, defaultBotName } from "./join-meeting";
export type { JoinOptions, JoinResult } from "./join-meeting";
export { resolvePlatform } from "./platforms";
export type { Platform } from "./platforms";

// The seam to the embedder: state hooks, the config shape, this launch's join_policy.
export { setHooks, setJoinPolicy, joinPolicy } from "./_host";
export type { BotConfig, Hooks, JoinState } from "./_host";
export { DEFAULT_JOIN_POLICY, normalizeJoinPolicy } from "./policy";
export type { JoinPolicy, JoinPolicyInput } from "./policy";

// The browser the join expects: launch flags and the English pin.
export { JOIN_BROWSER_ARGS, getJoinBrowserArgs, getDisplayFillBrowserArgs } from "./browser-args";
export {
  PINNED_UI_LOCALE, UI_LOCALE_MISMATCH, UiLocaleMismatchError, classifyUiLanguage, checkUiLocale,
} from "./shared/ui-locale";
export type { UiLocaleReading } from "./shared/ui-locale";

// Typed failures. AdmissionError carries the outcome the embedder maps to retry or no retry.
// Its outcomes: denial, lobby_timeout, join_failure, auth_session_missing, meeting_not_found.
export { AdmissionError } from "./shared/admission";
export type { AdmissionOutcome } from "./shared/admission";

// The live view for a person or an agent to watch and unblock a join.
export { startDebugView } from "./shared/debug-view";

// Per platform: join, wait for admission, check silently, leave, watch for removal.
export {
  joinGoogleMeeting, AuthSessionError, waitForGoogleMeetingAdmission, checkForGoogleAdmissionSilent,
  GoogleJoinRefusedError, GoogleKnockExpiredError, GOOGLE_JOIN_REFUSED, GOOGLE_GUEST_BLOCKED, googleKnockConfig,
  prepareForRecording, leaveGoogleMeet, startGoogleRemovalMonitor,
} from "./googlemeet";

export { joinMicrosoftTeams } from "./msteams/join";
export { waitForTeamsMeetingAdmission } from "./msteams/admission";
export { checkForTeamsAdmissionSilent } from "./msteams/admission-signals";
export { prepareForRecording as prepareForTeamsRecording, leaveMicrosoftTeams } from "./msteams/leave";
export { startTeamsRemovalMonitor } from "./msteams/removal";
export {
  TeamsJoinRedirectError, TEAMS_AUTH_REDIRECT, TEAMS_OFF_MEETING_ORIGIN,
  isMicrosoftLoginUrl, isTeamsMeetingUrl,
} from "./msteams/auth-redirect";
export type { TeamsJoinRedirectReason } from "./msteams/auth-redirect";
export {
  TeamsPreJoinBlockedError, TEAMS_PREJOIN_BLOCKED, teamsDisplayNameDisallowedChars,
} from "./msteams/prejoin-blocked";

export { buildZoomWebClientUrl } from "./zoom/url";
export { joinZoomMeeting } from "./zoom/join";
export { waitForZoomMeetingAdmission, checkForZoomAdmissionSilent } from "./zoom/admission";
export { leaveZoomMeeting, dismissZoomPopups } from "./zoom/leave";
export { startZoomRemovalMonitor } from "./zoom/removal";
export { stopZoomIncomingVideo, incomingVideoStep, ZOOM_INCOMING_VIDEO_SELECTORS } from "./zoom/incoming-video";
export type {
  IncomingVideoOutcome, IncomingVideoStep, IncomingVideoSelectors, StopIncomingVideoOptions,
} from "./zoom/incoming-video";
export { describeZoomSignInCookies, ZOOM_SIGNIN_COOKIE_NAMES } from "./zoom/session-diagnostic";
export type { JarCookie } from "./zoom/session-diagnostic";

export { buildJitsiMeetingUrl } from "./jitsi/url";
export { joinJitsiMeeting } from "./jitsi/join";
export { waitForJitsiMeetingAdmission, checkForJitsiAdmissionSilent } from "./jitsi/admission";
export { leaveJitsiMeeting } from "./jitsi/leave";
export { startJitsiRemovalMonitor } from "./jitsi/removal";
export { askFrame, framesOf, resolveConferenceFrame } from "./jitsi/frame";

export { joinNextcloudTalkMeeting } from "./nextcloudtalk/join";
export { waitForNextcloudTalkMeetingAdmission } from "./nextcloudtalk/admission";
export { leaveNextcloudTalkMeeting } from "./nextcloudtalk/leave";
export { startNextcloudTalkRemovalMonitor } from "./nextcloudtalk/removal";
// The capture bridge names per-track channels from these tiles.
export { talkTileSelector, talkTileNameSelector } from "./nextcloudtalk/selectors";

export { joinTelemostMeeting, buildTelemostMeetingUrl, isTelemostHost } from "./telemost/join";
export { waitForTelemostMeetingAdmission, checkForTelemostAdmissionSilent } from "./telemost/admission";
export { leaveTelemostMeeting } from "./telemost/leave";
export { startTelemostRemovalMonitor } from "./telemost/removal";
// The frame Telemost renders the call in (a same-origin iframe inside the messenger shell): an
// embedder's page-side capture must run there.
export { callFrame as telemostCallFrame } from "./telemost/admission";

/**
 * The version of this surface. A hot join bundle (bot-hot.v1) is signed with this number and a bot
 * loads a bundle only when it matches the one it was compiled against; otherwise it runs the module
 * inside its image. Raise it when an export the bot uses changes shape or goes away, or when an older
 * bundle would take joining behaviour away that this image has.
 * 3: Vexa 1.0. The bots before it carry 1 or 2; a bundle made for either is refused, and the bot runs its own.
 * An older bundle can also start a display server when admission is delayed.
 */
export const JOIN_API_VERSION = 3;

/** Filled in when the module is packed as a hot bundle; "baked" when it is the copy inside the image. */
declare const __JOIN_BUNDLE_VERSION__: string | undefined;
export const JOIN_BUNDLE_VERSION: string =
  typeof __JOIN_BUNDLE_VERSION__ === "string" ? __JOIN_BUNDLE_VERSION__ : "baked";

/** The in-meeting microphone control's selectors on `platform` (#1866), for a voice bot that READS
 *  the mic's state before it clicks it. Zoom has none on purpose: its join leaves a voice bot's mic
 *  on (Zoom grants audio only then) and the bot does not touch it. */
export function micButtonSelectors(platform: string): string[] {
  if (platform === "google_meet") return [...googleMicButtonSelectors];
  if (platform === "teams") return [...teamsMicButtonSelectors];
  if (platform === "jitsi") return [...jitsiMicButtonSelectors];
  return [];
}
