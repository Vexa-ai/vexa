/**
 * join_policy — every retry, wait and timeout of the joining layer, in ONE object.
 *
 * The join module reads these numbers from here and nowhere else: no constants in the platform
 * files, no environment variables. The same object also carries the control plane's joining retries
 * (fields marked `"reader": "meeting-api"` in the bounds table: the Meet re-spawn on new pods and the
 * re-spawn after a transient failure), so one policy states every retry of a launch. The embedder (the bot) hands the policy in through
 * `joinMeeting(page, { joinPolicy })`; the bot gets it from its invocation (`joinPolicy`), and
 * meeting-api chooses it per launch (the rollout's default or a variant). A launch without a policy
 * runs DEFAULT_JOIN_POLICY.
 *
 * Every field is bounded. A value outside its bounds, of the wrong type, or unknown never fails a
 * join: that one field keeps its default and the problem is reported (`normalizeJoinPolicy().problems`),
 * which the bot logs. The issued lobby budget (automaticLeave.waitingRoomTimeout) still bounds every
 * knock and wait.
 *
 * The same bounds are checked by meeting-api before a policy is ever sent
 * (meeting_api/join_control/policy.py) — keep the two tables identical (join-policy.test.ts and
 * test_join_control.py both read join-policy.bounds.json).
 */
import BOUNDS from "./join-policy.bounds.json";

export interface GoogleMeetJoinPolicy {
  /** Knocks per join, the first included. Meet refuses ~half of knocks at random (refusal.ts). */
  maxKnocks: number;
  /** Extra wait before knocks 2..n; the last value repeats. Empty = none. */
  reknockBackoffMs: number[];
  /** Wipe the anonymous guest's Google cookies/storage before a re-knock (never for a signed-in bot). */
  reknockWipe: boolean;
  /** Poll cadence of the lobby selector resolvers. */
  selectorPollMs: number;
  /** Lobby render time before the diagnostic CTA scan may run. */
  ctaScanGraceMs: number;
  /** How long the anonymous flow waits for the name input. */
  nameInputTimeoutMs: number;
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
}

export interface ZoomJoinPolicy {
  /** Passes over the camera/mic permission dialog before joining. */
  permissionDialogTries: number;
  /** Reads of the in-meeting controls before a silent admission check says "not admitted". */
  admissionCheckTries: number;
  /** How long a join held by Zoom ("host has not started") is waited out. */
  hostNotStartedMaxWaitMs: number;
}

export interface JitsiJoinPolicy {
  /** Reads of the in-meeting controls before a silent admission check says "not admitted". */
  admissionCheckTries: number;
}

/** meeting-api's re-spawn after a transient join failure (lifecycle/retry.py); this module never reads it. */
export interface RetryJoinPolicy {
  /** Tries per meeting, the first spawn included. */
  maxAttempts: number;
  /** Wait before retry 1, 2, …; the last value repeats. */
  backoffMs: number[];
}

export interface JoinPolicy {
  google_meet: GoogleMeetJoinPolicy;
  teams: TeamsJoinPolicy;
  zoom: ZoomJoinPolicy;
  jitsi: JitsiJoinPolicy;
  retry: RetryJoinPolicy;
}

/** A policy as it arrives: any subset, per platform. */
export type JoinPolicyInput = { [P in keyof JoinPolicy]?: Partial<JoinPolicy[P]> };

type Bound = { default: unknown; min?: number; max?: number; type: "int" | "bool" | "int_list"; each_max?: number; total_max?: number; reader?: "meeting-api" };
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
  }
  return { policy, problems };
}

export const JOIN_POLICY_BOUNDS = BOUNDS;
