/**
 * Typed join-failure evidence, produced AT THE SOURCE.
 *
 * The bot is the only party that sees the platform: the page's verdict, the message the join layer
 * threw, and the clock that tells a twenty-second refusal from a thirteen-minute wait nobody answered.
 * The control plane sees none of it.
 *
 * So the classification happens HERE, on the evidence, and rides the terminal lifecycle.v1 event as
 * `join_evidence`. The control plane mirrors this taxonomy (`vexa_meeting_api/bots/lifecycle/join_evidence/`)
 * and re-derives a verdict when a producer sends none — the two implementations must stay in step,
 * and the shared vocabulary below is the contract between them.
 *
 * TWO AXES, deliberately independent:
 *   - `JoinFailureReason`      — WHAT happened.
 *   - `JoinFailureAttribution` — WHO it belongs to. This is what makes a reliability metric
 *     possible: a user who stopped their own bot and a host who never clicked admit are not
 *     software failures, and a rate that counts them is not a reliability rate.
 *
 * FAIL-OPEN, absolutely. This module describes a run that has ALREADY ended. Every export is total —
 * it returns a verdict or `undefined` and never throws — and the orchestrator additionally guards
 * every call site. Evidence that cannot be produced must degrade to a less-informative terminal
 * event, NEVER to a changed join outcome.
 *
 * Rides lifecycle.v1 additively (the contract ingests liberally, `additionalProperties: true`) — the
 * same no-seal-bump path `infra_fault` and `stt_fault` already take. The sealed `CompletionReason`
 * enum is untouched: it drives retry policy, and this is a diagnostic axis, not a retry input.
 *
 * Run its tests: tsx src/join/tests/evidence.test.ts
 */
import type { FailureStage } from '../config/index.js';
import type { JoinOutcome, JoinSignals } from '../orchestrator/ports.js';

/**
 * WHAT happened — see the Python mirror for the per-value ownership rationale.
 *
 * ONE WORD PER FACT: where this axis names a fact the sealed lifecycle.v1 / api.v1 enums already
 * name, it reuses THEIR word, so the two vocabularies layer instead of needing a translation table.
 * Where the fact differs, so does the word — `stopped_while_joining` is deliberately not api.v1's
 * `stopped_before_admission`, which is a different field with a near-but-not-identical meaning.
 */
export type JoinFailureReason =
  /** The platform or its host actively DENIED us (moderator deny, automated-join block, captcha). */
  | 'awaiting_admission_rejected'
  /** We reached the waiting room and nobody ever answered; the lobby budget ran out. */
  | 'awaiting_admission_timeout'
  /** Authenticated mode found a signed-out browser profile — the session is dead. */
  | 'auth_session_missing'
  /** The platform says no meeting exists behind the link: a wrong, expired or cancelled one. */
  | 'meeting_not_found'
  /** The page loaded but no admission signal ever appeared (selector rot / platform UI change). */
  | 'never_reached_lobby'
  /** We never got as far as the meeting page (navigation error, off-origin redirect, closed target). */
  | 'navigation_failure'
  /** The meeting page rendered in a language other than the bot's pinned English (a signed-in
   *  account's own language), so the join layer could not read the lobby or a rejection. */
  | 'ui_locale_mismatch'
  /** The USER stopped the run while the bot was still knocking. Not a failure. */
  | 'stopped_while_joining'
  /** The platform refused before a host saw a request (Google Meet's 403). Typed by meeting-api on the
   *  final refusal of every bot pod (lifecycle/meet_respawn.py), and here for a meeting that does not
   *  admit browser guests, which no further knock or pod can change. */
  | 'platform_join_refused'
  /** The signals do not support a verdict. `detail` carries what was observed. */
  | 'unknown';

/** WHO it belongs to — the axis the reliability gate reads (`system_failure_rate`). */
export type JoinFailureAttribution =
  /** We failed to do our job: the join flow, navigation, the session, a crash. */
  | 'system_fault'
  /** The user ended it themselves. Excluded from the gate metric's denominator entirely. */
  | 'user_action'
  /** The meeting's host decided — denied us, or never answered. A funnel outcome, not a defect. */
  | 'host_action'
  /** The platform itself refused or changed under us, positively identified. Exogenous. */
  | 'exogenous_platform'
  /** No owner is supportable from the evidence. Never quietly folded into any of the above. */
  | 'unknown';

/** The `join_evidence` block as it rides the terminal lifecycle.v1 event. */
export interface JoinEvidence {
  reason: JoinFailureReason;
  attribution: JoinFailureAttribution;
  /** Always `'bot'` from here — the control plane uses it to weight first-hand over inferred. */
  source: 'bot';
  stage?: FailureStage;
  /** The platform's own signal, trimmed + capped: the string that TRIGGERED this classification. */
  detail?: string;
  timings?: { time_to_lobby_ms?: number; time_in_lobby_ms?: number; total_ms?: number };
  lobby_budget_ms?: number;
  /** The cluster node this attempt ran on (the pod's `spec.nodeName`, from VEXA_NODE_NAME). The
   *  platform retry places the next attempt elsewhere; absent when the runtime does not say. */
  node?: string;
  /** Where the join-failure screenshot was stored (meeting-api's answer); absent when none was. */
  screenshot_key?: string;
  /** What the platform itself returned at the refusal, capped; meeting-api redacts it. */
  platform_response?: { call?: string; status?: number; body?: string; page_text?: string;
    refused_at?: 'before_cta' | 'after_cta'; cta?: 'ask_to_join' | 'join_now' | 'switch_here' | 'other' | 'none' };
}

/** The most of any one platform-response text carried in the evidence. */
export const PLATFORM_RESPONSE_MAX_CHARS = 2000;

/** The platform's answer, kept to its four known fields, each typed and capped; undefined when empty. */
export function platformResponseOf(raw: unknown): JoinEvidence['platform_response'] {
  if (!raw || typeof raw !== 'object') return undefined;
  const r = raw as Record<string, unknown>;
  const text = (v: unknown) => (typeof v === 'string' && v.trim() ? v.slice(0, PLATFORM_RESPONSE_MAX_CHARS) : undefined);
  const out: NonNullable<JoinEvidence['platform_response']> = {};
  const call = text(r.call); if (call) out.call = call.slice(0, 120);
  if (Number.isInteger(r.status) && (r.status as number) >= 100 && (r.status as number) <= 599) out.status = r.status as number;
  const body = text(r.body); if (body) out.body = body;
  const page = text(r.page_text); if (page) out.page_text = page;
  if (r.refused_at === 'before_cta' || r.refused_at === 'after_cta') out.refused_at = r.refused_at;
  if (typeof r.cta === 'string' && ['ask_to_join', 'join_now', 'switch_here', 'other', 'none'].includes(r.cta)) out.cta = r.cta as never;
  return Object.keys(out).length ? out : undefined;
}

/** Cap the free-text platform signal so a stack trace can never bloat `meeting.data`. Mirrors the
 *  Python `DETAIL_MAX_CHARS`; over-long details are TRUNCATED, never dropped. */
export const DETAIL_MAX_CHARS = 500;

/** How much of the issued lobby budget must be burned for a lobby exit to read as EXPIRY rather
 *  than a refusal. Mirrors the Python `LOBBY_EXPIRY_FRACTION` — see there for why it is not 1.0. */
export const LOBBY_EXPIRY_FRACTION = 0.9;

/** Transport/browser-level markers that positively identify a NAVIGATION failure. Mechanical
 *  strings, not interpretations of meeting state — matching one is reading evidence, not guessing. */
const NAVIGATION_MARKERS = [
  'net::err',
  'err_name_not_resolved',
  'err_connection',
  'target closed',
  'target page, context or browser has been closed',
  'page closed',
  'navigating to',
  'navigation failed',
  'teams_auth_redirect',
  'teams_off_meeting_origin',
  'cannot infer platform',
  'unsupported platform',
  // Our own control plane being unreachable at boot: the bot deliberately never navigated to the
  // meeting. It never got as far as the page, which is what this reason means.
  'control_plane_unreachable',
];

/** The reason code @vexa/join's UiLocaleMismatchError message starts with. */
const UI_LOCALE_MISMATCH_MARKER = 'ui_locale_mismatch';

/** Markers that identify a PLATFORM-POLICY refusal (not a human's decision) → exogenous. */
const PLATFORM_POLICY_MARKERS = [
  'zoom_requires_rtms',
  // @vexa/join: Zoom lets only its own app into the meeting (end-to-end encryption).
  'zoom_app_only',
  'blocks automated browser joins',
  'recaptcha',
  'captcha',
  'bot detection',
  'bot-detection',
  // @vexa/join: Meet showed an error page instead of the meeting. No host refused.
  'google_meet_error_page',
  'unusual traffic',
  // @vexa/join GoogleJoinRefusedError: Meet answered the knock with "You can't join this video call"
  // (CreateMeetingDevice 403). No request reached the host.
  'google_meet_join_refused',
  // @vexa/join: the Teams meeting takes no anonymous guests. No request reached the host.
  'teams_anonymous_join_refused',
];

/** Markers that identify a refusal the caller's own launch caused (@vexa/join: the meeting asks for a passcode the
 *  launch did not give, or a Jitsi room does not take the password the launch gave). No host decided it. */
const USER_ACTION_MARKERS = ['passcode_required', 'password_wrong'];

/** Markers that identify the platform's own failed join (@vexa/join: Teams showed "Connection failed" or the like,
 *  Zoom its window "Joining Meeting Timeout or Browser restriction"), or its page covered by a window the bot does not know.
 *  Nobody refused, and when it came says nothing of who did: what failed is not known. */
const PLATFORM_JOIN_FAILED_MARKERS = ['teams_join_failed', 'zoom_join_failed', 'zoom_page_covered'];

/** Markers that identify a meeting that does not admit a guest from a browser at all (@vexa/join
 *  GOOGLE_GUEST_BLOCKED): Meet's own answer to every knock, on the meeting's own setting. */
const GUEST_BLOCKED_MARKERS = ['cannot resolve this meeting due to the client'];

/** Markers that identify Zoom refusing the bot itself (@vexa/join): its anti-bot wall, or a meeting only its own app may
 *  enter. The run still ends `awaiting_admission_rejected`, which callers read; the evidence says who refused. */
const ZOOM_REFUSED_MARKERS = ['zoom_requires_rtms', 'zoom_app_only'];

/** Markers that identify OUR admission flow as the thing that broke — the join layer could not read
 *  the platform's state at all. A wait that ended this way is not a host declining to admit. */
const ADMISSION_FLOW_FAULT_MARKERS = [
  'no meeting indicators found',
  'could not determine',
  'selector',
  'waiting for selector',
  'no admission signal',
];

/** Markers that identify the PLATFORM ending an unanswered knock on its own clock (Meet's
 *  "No one responded to your request to join the call", about 10 min in). Nobody refused: the
 *  wait expired, whatever share of our own budget it burned. */
const PLATFORM_ENDED_KNOCK_MARKERS = [
  'google meet ended the join request',
];

/** The refusals above that no host decided. */
const PLATFORM_REFUSED_MARKERS = [...GUEST_BLOCKED_MARKERS, ...ZOOM_REFUSED_MARKERS];

/** Default owner per typed reason; moved only by positive evidence in `detail`. */
const ATTRIBUTION_BY_REASON: Record<JoinFailureReason, JoinFailureAttribution> = {
  awaiting_admission_rejected: 'host_action',
  awaiting_admission_timeout: 'host_action',
  auth_session_missing: 'system_fault',
  meeting_not_found: 'user_action',
  never_reached_lobby: 'system_fault',
  navigation_failure: 'system_fault',
  ui_locale_mismatch: 'system_fault',
  stopped_while_joining: 'user_action',
  platform_join_refused: 'system_fault',
  unknown: 'unknown',
};

/** Trim + cap the producer's message. Blank/absent → `undefined`. */
export function cleanDetail(detail: unknown): string | undefined {
  if (typeof detail !== 'string') return undefined;
  const text = detail.trim();
  if (!text) return undefined;
  return text.length <= DETAIL_MAX_CHARS ? text : `${text.slice(0, DETAIL_MAX_CHARS - 1)}…`;
}

/** A non-negative integer millisecond count, or `undefined`. Never NaN, never negative. */
function millis(value: unknown): number | undefined {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return undefined;
  return Math.round(value);
}

function matches(text: string | undefined, markers: readonly string[]): boolean {
  if (!text) return false;
  const lowered = text.toLowerCase();
  return markers.some((m) => lowered.includes(m));
}

/**
 * Classify a non-admitted join from the driver's verdict + the signals it gathered.
 *
 * Order is evidence strength, strongest first:
 *  1. The driver's own typed outcome, where it is already precise (`auth_missing`, `rejected`).
 *  2. A transport marker in the platform's message — checked before the stage buckets, because a
 *     browser that never loaded the page can die at any stage.
 *  3. Reached the lobby: the only exits without admission are a denial (case 1) or the budget
 *     expiring. Burned ≥ `LOBBY_EXPIRY_FRACTION` of the issued budget ⇒ expiry; out well inside it
 *     with no denial ⇒ the platform ended our wait, read off the timing signature.
 *  4. Never reached the lobby but was on the page ⇒ no admission signal ever appeared.
 *  5. Otherwise `unknown`, with the detail preserved.
 */
export function classifyJoinFailure(
  outcome: Exclude<JoinOutcome, 'admitted'> | 'stopped',
  signals: JoinSignals = {},
): JoinFailureReason {
  try {
    if (outcome === 'stopped') return 'stopped_while_joining';
    if (outcome === 'auth_missing') return 'auth_session_missing';
    if (outcome === 'not_found') return 'meeting_not_found';

    const detail = cleanDetail(signals.detail);
    if (matches(detail, NAVIGATION_MARKERS)) return 'navigation_failure';
    // The join layer's own typed verdict that the page was not in English: every reading it made
    // on that page (a timeout, a "rejection") is untrusted, so this outranks the outcome.
    if (matches(detail, [UI_LOCALE_MISMATCH_MARKER])) return 'ui_locale_mismatch';
    // The platform said its own join failed: no timing below can make that a host's refusal.
    if (matches(detail, PLATFORM_JOIN_FAILED_MARKERS)) return 'unknown';

    // Refused before any host was asked, and no knock can pass: the platform's refusal, never a host's.
    if (outcome === 'rejected' && matches(detail, PLATFORM_REFUSED_MARKERS)) return 'platform_join_refused';

    // A typed denial (or a bot-detection block, which is the platform refusing us just as flatly)
    // is a verdict, not an inference — it outranks any timing.
    if (outcome === 'rejected' || outcome === 'blocked') return 'awaiting_admission_rejected';

    // The platform's own expiry, positively identified: a timeout, not the timing guess below.
    if (outcome === 'timeout' && matches(detail, PLATFORM_ENDED_KNOCK_MARKERS)) return 'awaiting_admission_timeout';

    if (signals.reachedLobby) {
      const inLobby = millis(signals.timeInLobbyMs);
      const budget = millis(signals.lobbyBudgetMs);
      if (inLobby !== undefined && budget) {
        return inLobby >= budget * LOBBY_EXPIRY_FRACTION ? 'awaiting_admission_timeout' : 'awaiting_admission_rejected';
      }
      return 'awaiting_admission_timeout';
    }

    if (outcome === 'timeout') return 'awaiting_admission_timeout';
    if (signals.reachedLobby === false) return 'never_reached_lobby';
    return 'unknown';
  } catch {
    return 'unknown';
  }
}

/**
 * WHO the failure belongs to. Starts from the typed reason's default owner and moves it only on
 * positive evidence: a platform-policy refusal is exogenous rather than the host's doing, and an
 * admission wait that ended because our join layer went blind is ours rather than the host's.
 */
export function attributeJoinFailure(
  reason: JoinFailureReason,
  detail?: string,
): JoinFailureAttribution {
  try {
    const base = ATTRIBUTION_BY_REASON[reason] ?? 'unknown';
    const text = cleanDetail(detail);
    if (!text) return base;
    if (reason === 'awaiting_admission_rejected' && matches(text, PLATFORM_POLICY_MARKERS)) {
      return 'exogenous_platform';
    }
    if (reason === 'awaiting_admission_rejected' && matches(text, USER_ACTION_MARKERS)) {
      return 'user_action';
    }
    if (reason === 'platform_join_refused' && matches(text, PLATFORM_REFUSED_MARKERS)) {
      return 'exogenous_platform';
    }
    if (reason === 'awaiting_admission_timeout' && matches(text, ADMISSION_FLOW_FAULT_MARKERS)) {
      return 'system_fault';
    }
    return base;
  } catch {
    return 'unknown';
  }
}

/**
 * Build the `join_evidence` block for a terminal event. Only known keys are emitted — an absent
 * timing is ABSENT, never a zero: "zero ms in the lobby" and "nobody measured" are different facts.
 *
 * Total by contract: any fault yields `undefined`, and the caller emits its terminal regardless.
 */
export function buildJoinEvidence(
  outcome: Exclude<JoinOutcome, 'admitted'> | 'stopped',
  stage: FailureStage | undefined,
  signals: JoinSignals = {},
): JoinEvidence | undefined {
  try {
    const detail = cleanDetail(signals.detail);
    const reason = classifyJoinFailure(outcome, signals);
    const evidence: JoinEvidence = {
      reason,
      attribution: attributeJoinFailure(reason, detail),
      source: 'bot',
    };
    if (stage) evidence.stage = stage;
    if (detail) evidence.detail = detail;
    const timings: NonNullable<JoinEvidence['timings']> = {};
    const toLobby = millis(signals.timeToLobbyMs);
    const inLobby = millis(signals.timeInLobbyMs);
    const total = millis(signals.totalMs);
    if (toLobby !== undefined) timings.time_to_lobby_ms = toLobby;
    if (inLobby !== undefined) timings.time_in_lobby_ms = inLobby;
    if (total !== undefined) timings.total_ms = total;
    if (Object.keys(timings).length > 0) evidence.timings = timings;
    const budget = millis(signals.lobbyBudgetMs);
    if (budget !== undefined) evidence.lobby_budget_ms = budget;
    const answered = platformResponseOf(signals.platformResponse);
    if (answered) evidence.platform_response = answered;
    return evidence;
  } catch {
    return undefined;
  }
}
