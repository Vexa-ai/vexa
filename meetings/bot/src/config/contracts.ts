/**
 * TS mirrors of the meetings published schemas the bot PRODUCES / CONSUMES, plus the
 * lifecycle.v1 state machine the orchestrator obeys.
 *
 * These are language-neutral schemas at a service boundary (lifecycle.v1 → meeting-api,
 * transcript.v1 → collector, acts.v1 ← control plane). The wire format is JSON Schema
 * (`meetings/shared/contracts/*.v1/`, validated by `gate:schema`); this file is the compile-time
 * shadow for the TS producer — kept structurally in lock-step with those `.schema.json`
 * files. The `canTransition` machine is the README's legal-transition table made
 * executable (lifecycle.v1/README.md) — the impl enforces what the contract documents.
 */

import type { RetainedMeetingContext } from '../orchestrator/retained-context.js';
import type { Invocation } from './config.js';

// ── lifecycle.v1 ──────────────────────────────────────────────────────────────────────

export type BotStatus =
  | 'joining'
  | 'awaiting_admission'
  | 'active'
  | 'needs_help'
  | 'completed'
  | 'failed';

export type CompletionReason =
  | 'stopped'
  | 'left_alone'
  | 'startup_alone'
  | 'evicted'
  | 'awaiting_admission_timeout'
  | 'awaiting_admission_rejected'
  | 'join_failure'
  | 'auth_session_missing'
  | 'meeting_not_found'
  | 'validation_error'
  | 'max_bot_time_exceeded';

export type FailureStage = 'requested' | 'joining' | 'awaiting_admission' | 'active';

/** One lifecycle.v1 status report. `connection_id` + `status` always; the rest are
 *  state-dependent terminal forensics. Mirrors `#/$defs/LifecycleEvent`. */
export interface LifecycleEvent {
  connection_id: string;
  container_id?: string;
  status: BotStatus;
  /** Time the producer observed this lifecycle transition. Callback receipt time is not an
   *  admission/departure clock: delivery may be delayed or retried. */
  timestamp?: string;
  reason?: string;
  exit_code?: number;
  completion_reason?: CompletionReason;
  failure_stage?: FailureStage;
  bot_logs?: string[];
  bot_resources?: { peak_memory_bytes?: number; cpu_usage_usec?: number; [k: string]: unknown };
  speaker_events?: unknown[];
  /** Who was in the meeting and when the platform showed them speaking, on the TERMINAL event only.
   *  Absent when nobody was observed. meeting-api persists it at `meeting.data.retained_context`. */
  retained_context?: RetainedMeetingContext;
  /** Machine-readable infra-fault tag on a pre-join control-plane-unreachable abort (#530).
   *  Additive field: lifecycle.v1 ingests liberally (additionalProperties:true), so this rides
   *  the SEALED contract WITHOUT a schema/seal bump — it carries the attribution the sealed
   *  CompletionReason enum does not (see orchestrator.ts CONTROL_PLANE_UNREACHABLE). */
  infra_fault?: string;
  /** The control-plane channels found unreachable when `infra_fault` is set (e.g. the
   *  meeting-api callback and/or redis). Additive; same liberal-ingestion rationale. */
  unreachable_channels?: string[];
  /** TYPED join-failure evidence on a pre-active `failed` terminal (#1059, #1058): what happened,
   *  who it belongs to, the stage timings, and the platform's own signal. See `join/evidence.ts`.
   *  Additive on lifecycle.v1 exactly as `infra_fault`/`stt_fault` are — the sealed contract
   *  ingests liberally, so no schema bump is needed to carry it. The control plane persists it at
   *  `meeting.data.join_evidence`; a bot that omits it still gets a derived verdict there. */
  /** Every stretch of captured audio the lanes will never transcribe, on the TERMINAL event only.
   *  Additive on lifecycle.v1 exactly as `stt_fault` is; meeting-api persists it
   *  at `meeting.data.transcript_gaps`. Times are epoch seconds + ISO, like transcript.v1. */
  transcript_gaps?: Array<{
    start: number;
    end: number;
    absolute_start_time: string;
    absolute_end_time: string;
    speaker?: string;
    reason: string;
  }>;
  /** How loud the call was, on the TERMINAL event only: numbers and lane names (`ch-<n>`, `ch-?`, `mixed`) only.
   *  Additive on lifecycle.v1; meeting-api keeps it at `meeting.data.audio_levels` and sends it in no answer and
   *  no webhook. See `transcription/audio-levels.ts`. */
  audio_levels?: {
    active_rms_p50: number;
    active_rms_p10: number;
    over_silence_s: number;
    lanes: Array<{ lane: string; active_s: number; active_rms_p50: number; active_rms_p10: number; over_silence_s: number }>;
  };
  join_evidence?: {
    reason: string;
    attribution: string;
    source?: string;
    stage?: FailureStage;
    detail?: string;
    timings?: { time_to_lobby_ms?: number; time_in_lobby_ms?: number; total_ms?: number };
    lobby_budget_ms?: number;
    /** The node this attempt ran on, and the stored join-failure screenshot (additive). */
    node?: string;
    screenshot_key?: string;
  };
}

/** The legal transitions — the machine the bot MUST obey (lifecycle.v1/README.md). */
export const LIFECYCLE_TRANSITIONS: Record<BotStatus, readonly BotStatus[]> = {
  // `needs_help` straight from `joining`: a blocker can stand in front of the waiting room (Meet's
  // "Gemini is taking notes" dialog, a captcha), and the escalation must reach the user instead of
  // being dropped as illegal while the bot polls out its whole admission budget.
  joining: ['awaiting_admission', 'active', 'needs_help', 'failed'],
  awaiting_admission: ['active', 'needs_help', 'failed'],
  // Back to `awaiting_admission`: help asked for in front of the waiting room (Meet's slow pre-join
  // page reads as an unknown block after 10 s) is over once the waiting room shows.
  needs_help: ['awaiting_admission', 'active', 'failed'],
  active: ['completed', 'failed'],
  completed: [],
  failed: [],
};

export const TERMINAL_STATUSES: readonly BotStatus[] = ['completed', 'failed'];

export function isTerminal(s: BotStatus): boolean {
  return TERMINAL_STATUSES.includes(s);
}

/** True iff `to` is a legal next state from `from`. */
export function canTransition(from: BotStatus, to: BotStatus): boolean {
  return LIFECYCLE_TRANSITIONS[from].includes(to);
}

// ── acts.v1 ───────────────────────────────────────────────────────────────────────────

/** A control-plane → bot command. Discriminated by `action` (acts.v1 `#/$defs/Act`). */
export type Act =
  | { action: 'leave'; meeting_id?: number }
  | { action: 'reconfigure'; language?: string | null; task?: string | null; allowedLanguages?: string[] }
  | { action: 'speak'; text: string; voice?: string; id?: string }
  | { action: 'speak_audio'; url?: string; audioBase64?: string; id?: string }
  | { action: 'speak_stop' }
  | { action: 'chat_send'; text: string; id?: string }
  | { action: 'chat_read' }
  | { action: 'screen_show'; imageUrl?: string; text?: string }
  | { action: 'screen_stop' }
  | { action: 'avatar_set'; url: string }
  | { action: 'avatar_reset' };

export type ActAction = Act['action'];

export const ACT_ACTIONS: readonly ActAction[] = [
  'leave', 'reconfigure',
  'speak', 'speak_audio', 'speak_stop',
  'chat_send', 'chat_read',
  'screen_show', 'screen_stop', 'avatar_set', 'avatar_reset',
];

/** The redis pub/sub channel carrying a meeting's command bus (acts.v1). */
export const actsChannel = (meetingId: string | number): string => `bot_commands:meeting:${meetingId}`;

/** The id that keys a meeting's redis transcript and command channels: meeting-api's numeric meeting_id, else the
 *  native id or the connection id, so a bot run without meeting-api still has well-formed channels. */
export function meetingChannelId(inv: Invocation): string | number {
  return inv.meeting_id ?? inv.nativeMeetingId ?? inv.connectionId ?? 'session';
}

/** Narrow a raw decoded message to an Act (null for anything off-contract; unknown actions ignored). */
export function parseAct(msg: unknown): Act | null {
  if (!msg || typeof msg !== 'object') return null;
  const action = (msg as { action?: unknown }).action;
  if (typeof action !== 'string' || !(ACT_ACTIONS as readonly string[]).includes(action)) return null;
  return msg as Act;
}

// ── transcript.v1 ─────────────────────────────────────────────────────────────────────

export type Source = 'glow-bound' | 'provisional-cluster-id' | 'caption' | 'merged' | 'chat';

/** One speaker-attributed utterance. Mirrors transcript.v1 `#/$defs/TranscriptSegment`. */
export interface TranscriptSegment {
  segment_id: string;
  speaker: string;
  speaker_key?: string;
  text: string;
  start: number;
  end: number;
  language?: string | null;
  completed: boolean;
  absolute_start_time?: string;
  absolute_end_time?: string;
  source?: Source;
  confidence?: number;
  words?: { word: string; start: number; end: number; probability?: number }[];
}
