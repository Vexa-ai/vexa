/**
 * join_policy — every retry, wait and timeout of the joining layer, in ONE object.
 *
 * The join module reads these numbers from here and nowhere else: no constants in the platform
 * files, no environment variables. The same object also carries the control plane's joining retries
 * (fields marked `"reader": "meeting-api"` in the bounds table: the Meet re-spawn on new pods), so one
 * policy states every retry of a launch. The embedder (the bot) hands the policy in through
 * `joinMeeting(page, { joinPolicy })`; it comes from meeting-api per launch (bot-hot.v1). A launch
 * without a policy runs DEFAULT_JOIN_POLICY.
 *
 * Every field is bounded. A value outside its bounds, of the wrong type, or unknown never fails a
 * join: that one field keeps its default and the problem is reported (`normalizeJoinPolicy().problems`),
 * which the bot logs. A field whose bound names another one (`"under"`) and that is set to other than
 * its default must stay below that field's value: when it does not, both keep their defaults. A field
 * left at its default is not compared, even when the field it names was lowered. The issued lobby budget
 * (automaticLeave.waitingRoomTimeout) still bounds every knock and wait.
 *
 * The bounds are ONE file, join-policy.bounds.json beside this one: meeting-api (bot_hot) reads it too,
 * and checks a policy against it before the policy is ever sent.
 */
import BOUNDS from "./join-policy.bounds.json";

export interface GoogleMeetJoinPolicy {
  /** Knocks per join, the first included. Meet refuses ~half of knocks at random (refusal.ts). */
  maxKnocks: number;
  /** Extra wait before knocks 2..n; the last value repeats. Empty = none. */
  reknockBackoffMs: number[];
  /** Wipe the anonymous guest's Google cookies/storage before a re-knock (never for a signed-in bot). */
  reknockWipe: boolean;
  /** Requests a host may see per join, the first included. Meet ends an unanswered request after about
   *  10 min; above 1 the bot asks again while its lobby budget has room (refusal.ts). 1 = off. */
  maxRequests: number;
  /** Poll cadence of the lobby selector resolvers. */
  selectorPollMs: number;
  /** Lobby render time before the diagnostic CTA scan may run. */
  ctaScanGraceMs: number;
  /** How long the anonymous flow waits for the name input. */
  nameInputTimeoutMs: number;
  /** How long the guest's join button may take to appear after the name is in. */
  joinButtonTimeoutMs: number;
  /** Render time of the signed-in lobby before it is read. */
  signedInLobbySettleMs: number;
  /** How long "Join now", "Switch here" or "Ask to join" may take to appear in the signed-in lobby. */
  signedInJoinButtonTimeoutMs: number;
  /** The diagnostic CTA scan runs every Nth selector poll: it is a full-document walk. */
  ctaScanEveryPolls: number;
  /** How often the page is read while the bot waits to be let in. */
  admissionPollMs: number;
  /** A further request (maxRequests) is made only with at least this much of the lobby budget left. */
  requestMinBudgetMs: number;
  /** … and only after Meet kept the ended request open this long: one it ends sooner is not its
   *  10-minute expiry, and asking again on it could loop. */
  requestMinOpenMs: number;
  /** How long a captcha beside an error screen is left for a person to solve. */
  captchaSolveMs: number;
  /** Reads in a row (1.5 s apart) that must show the call is over before the bot counts as removed. */
  removalReads: number;
  /** Bot pods per meeting after a Meet refusal, the first included (meeting-api meet_respawn; 1 = off). */
  respawnPods: number;
  /** Wait before pod 2, 3, …; the last value repeats (meeting-api meet_respawn). */
  respawnDelaysMs: number[];
  /** No new pod starts later than this after the first (meeting-api meet_respawn). */
  respawnWindowMs: number;
}

export interface TeamsJoinPolicy {
  /** Passes over the post-"Join now" AV-confirmation modal (dismiss + re-click). */
  avModalTries: number;
  /** How long "Continue on this browser" may take to appear. */
  continueButtonTimeoutMs: number;
  /** How long the anonymous pre-join screen may take to appear. */
  prejoinReadyTimeoutMs: number;
  /** How long the name input may take to appear on the pre-join screen. */
  nameInputTimeoutMs: number;
  /** How long a visible "Join now" may stay disabled after the name is filled before the join stops. */
  joinNowEnableTimeoutMs: number;
  /** How long the second press of "Join now" may take. */
  joinNowRetryTimeoutMs: number;
  /** How often the page is read while the bot waits to be let in. */
  admissionPollMs: number;
  /** How long the page may show neither meeting, lobby nor denial before the join counts as failed. */
  transitionTimeoutMs: number;
}

export interface ZoomJoinPolicy {
  /** Passes over the camera/mic permission dialog before joining. */
  permissionDialogTries: number;
  /** Reads of the in-meeting controls before a silent admission check says "not admitted". */
  admissionCheckTries: number;
  /** How long a join held by Zoom ("host has not started") is waited out. */
  hostNotStartedMaxWaitMs: number;
  /** Wait before the page of a meeting whose host has not started is opened again. */
  hostNotStartedRetryMs: number;
  /** How often the pre-join page is read. */
  prejoinPollMs: number;
  /** How long the pre-join name field may take to appear. */
  nameInputTimeoutMs: number;
  /** The same on an organisation's own portal, where a person may have to click through first. */
  portalNameInputTimeoutMs: number;
  /** How long the app-only page must stay before it is the verdict and not a step of the page's load. */
  appOnlySettleMs: number;
  /** How long a saved account may sit on Zoom's sign-in page before it counts as signed out. */
  signedOutAfterMs: number;
  /** How long Join may stay disabled before it is clicked anyway. */
  joinEnableTimeoutMs: number;
  /** The same in a debug session while a captcha or a sign-in wall holds Join, for a person to clear it. */
  humanGateTimeoutMs: number;
  /** How often the page is read while the bot waits to be let in. */
  admissionPollMs: number;
  /** Reads in a row (3 s apart) without the Leave button before the bot may count as removed. */
  removalMisses: number;
  /** After the join, how long a missing Leave button or a navigation is not yet a removal. */
  removalGraceMs: number;
}

export interface JitsiJoinPolicy {
  /** Reads of the in-meeting controls before a silent admission check says "not admitted". */
  admissionCheckTries: number;
  /** How long to look for a deployment's sign-in landing and its guest entry. */
  guestEntryTimeoutMs: number;
  /** How long the pre-join name field may take to appear. */
  prejoinTimeoutMs: number;
  /** How long to look for the room-password prompt right after the join; the admission wait looks on. Also how long
   *  the prompt may stay up after the password was submitted before the room counts as refusing it (password_wrong). */
  passwordPromptTimeoutMs: number;
  /** How often the page is read while the bot waits to be let in. */
  admissionPollMs: number;
  /** Reads in a row (3 s apart) without the hang-up button, or without the embedded app, before the bot may count as removed. */
  removalMisses: number;
  /** Reads in a row in which the app says it is not in the conference before the bot counts as removed. */
  notJoinedReads: number;
  /** After the join, how long no sign counts as a removal. */
  removalGraceMs: number;
}

export interface NextcloudTalkJoinPolicy {
  /** How often the room is read while the bot waits to be let in; every third read may press "Join call". */
  admissionPollMs: number;
  /** Reads in a row (4 s apart) that must show the bot is out of the call before it counts as removed. */
  removalReads: number;
  /** After the join, how long the room is not yet read for a removal. */
  removalGraceMs: number;
}

export interface JoinPolicy {
  google_meet: GoogleMeetJoinPolicy;
  teams: TeamsJoinPolicy;
  zoom: ZoomJoinPolicy;
  jitsi: JitsiJoinPolicy;
  nextcloud_talk: NextcloudTalkJoinPolicy;
}

/** A policy as it arrives: any subset, per platform. */
export type JoinPolicyInput = { [P in keyof JoinPolicy]?: Partial<JoinPolicy[P]> };

type Bound = {
  default: unknown; min?: number; max?: number; type: "int" | "bool" | "int_list";
  each_max?: number; total_max?: number; under?: string; reader?: "meeting-api";
};
const TABLE = BOUNDS as unknown as Record<keyof JoinPolicy, Record<string, Bound>>;

function defaults(): JoinPolicy {
  const out: any = {};
  for (const [platform, fields] of Object.entries(TABLE)) {
    out[platform] = {};
    for (const [k, b] of Object.entries(fields)) out[platform][k] = Array.isArray(b.default) ? [...b.default] : b.default;
  }
  return out as JoinPolicy;
}

/** The policy a launch runs when none is handed in. Values = what prod ran before join_policy. */
export const DEFAULT_JOIN_POLICY: Readonly<JoinPolicy> = Object.freeze(defaults());

function fieldOk(b: Bound, v: unknown, policyForTotals: any, platform: string): boolean {
  if (b.type === "bool") return typeof v === "boolean";
  if (b.type === "int") return Number.isInteger(v) && (v as number) >= (b.min ?? -Infinity) && (v as number) <= (b.max ?? Infinity);
  if (b.type === "int_list") {
    if (!Array.isArray(v) || v.length > 20) return false;
    if (!v.every((n) => Number.isInteger(n) && n >= 0 && n <= (b.each_max ?? Infinity))) return false;
    if (b.total_max !== undefined) {
      // the waits a whole knock sequence can spend (knocks-1 waits, the last value repeating)
      const knocks = policyForTotals?.[platform]?.maxKnocks ?? 1;
      let total = 0;
      for (let k = 0; k < knocks - 1; k++) total += v.length ? v[Math.min(k, v.length - 1)] : 0;
      if (total > b.total_max) return false;
    }
    return true;
  }
  return false;
}

/**
 * Merge `input` over the defaults, field by field. Unknown platforms/fields and out-of-bounds values
 * are dropped (the default stays) and named in `problems`. Never throws.
 */
export function normalizeJoinPolicy(input: unknown): { policy: JoinPolicy; problems: string[] } {
  const policy = defaults();
  const problems: string[] = [];
  if (input === undefined || input === null) return { policy, problems };
  if (typeof input !== "object" || Array.isArray(input)) {
    return { policy, problems: ["joinPolicy is not an object; using the defaults"] };
  }
  // ints first, so a list's total is checked against the knock count it will actually run with
  const order = (fields: Record<string, Bound>) => Object.keys(fields).sort((a, b) => (fields[a].type === "int_list" ? 1 : 0) - (fields[b].type === "int_list" ? 1 : 0));
  for (const [platform, given] of Object.entries(input as Record<string, unknown>)) {
    const fields = TABLE[platform as keyof JoinPolicy];
    if (!fields) { problems.push(`joinPolicy.${platform}: unknown platform, ignored`); continue; }
    if (!given || typeof given !== "object" || Array.isArray(given)) { problems.push(`joinPolicy.${platform}: not an object, ignored`); continue; }
    for (const k of Object.keys(given)) if (!fields[k]) problems.push(`joinPolicy.${platform}.${k}: unknown field, ignored`);
    for (const k of order(fields)) {
      if (!(k in (given as any))) continue;
      const v = (given as any)[k];
      if (fieldOk(fields[k], v, policy, platform)) (policy as any)[platform][k] = Array.isArray(v) ? [...v] : v;
      else problems.push(`joinPolicy.${platform}.${k}=${JSON.stringify(v)} is out of bounds; using ${JSON.stringify(fields[k].default)}`);
    }
    const own = (policy as any)[platform];
    for (const [k, b] of Object.entries(fields)) {
      if (!b.under || own[k] === b.default || own[k] < own[b.under]) continue;
      problems.push(`joinPolicy.${platform}.${k}=${own[k]} is not under ${b.under}=${own[b.under]}; using the defaults of both`);
      own[k] = b.default;
      own[b.under] = fields[b.under].default;
    }
  }
  return { policy, problems };
}

export const JOIN_POLICY_BOUNDS = BOUNDS;
