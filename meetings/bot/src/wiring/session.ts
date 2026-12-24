/**
 * What every kind of session is given, and what it hands to the orchestrator.
 *
 * The kinds (browser-meeting.ts, call.ts, voice-note.ts, backend-meeting.ts) import this file; the choice between them
 * is session-kind.ts, which none of them knows.
 */
import type { SpeakerStreamManagerConfig } from '@vexa/gmeet-pipeline';
import type { Invocation } from '../config/index.js';
import type { ActsSource, AlonenessSource, JoinDriver, Pipeline } from '../orchestrator/ports.js';
import type { Orchestrator } from '../orchestrator/index.js';
import type { HotLaunch } from '../hot/env.js';
import type { createBotRecordingSink } from '../recording/chunk-sink.js';
import {
  createBotPipeline, createTranscribe, EmptyTranscriptWatch, type BotPipeline, type Transcribe,
} from '../transcription/index.js';
import type { ControlPlane } from './control-plane.js';
import type { Telemetry } from './telemetry.js';
import type { MeetingHealth } from './meeting-health.js';
import type { WiredLanguage } from './language.js';

export interface SessionParts {
  plane: ControlPlane;
  telemetry: Telemetry;
  health: MeetingHealth;
  language: WiredLanguage;
  /** The per-channel lane's window for this platform; undefined keeps the lane's own. */
  laneConfig?: SpeakerStreamManagerConfig;
  hotLaunch: HotLaunch;
}

export interface WiredSession {
  join: JoinDriver;
  pipeline: Pipeline;
  acts: ActsSource;
  aloneness: AlonenessSource;
  recording?: ReturnType<typeof createBotRecordingSink>;
  /** The hard cap on the active phase for this kind. */
  maxActiveMs: number;
  /** What this session may end by itself, given once the orchestrator exists. */
  onReady?(run: Pick<Orchestrator, 'stop' | 'crash'>): void;
  /** Log what the kind counted. */
  logStats?(): void;
  /** Close what the kind opened. Best-effort. */
  close?(): Promise<void>;
}

/** The transcription engine of a session: every fault is counted for the terminal event and logged as it comes. */
export function engineFor(
  inv: Invocation,
  parts: SessionParts,
  opts: Pick<NonNullable<Parameters<typeof createBotPipeline>[2]>, 'onObservation' | 'channelKey'> & {
    /** Wraps the speech-to-text call (the deaf-lane watch). */
    watch?: (t: Transcribe) => Transcribe;
  } = {},
): BotPipeline {
  const { watch = (t: Transcribe) => t, ...rest } = opts;
  const empty = new EmptyTranscriptWatch(inv.platform);
  const lane = createBotPipeline(inv, empty.sink(parts.telemetry.transcript), {
    transcribe: empty.transcribe(watch(parts.telemetry.tapTranscribe(createTranscribe(inv, parts.language.control)))),
    languageControl: parts.language.control,
    config: parts.laneConfig,
    onError: (e) => { parts.health.sttFaults.record(e); console.error(`[bot] pipeline fault: ${String(e)}`); },
    ...rest,
  });
  // A meeting that is not transcribed ends without words by design.
  const transcribing = inv.transcribeEnabled !== false && !!inv.transcriptionServiceUrl;
  const engine = transcribing ? empty.lane(lane) : lane;
  parts.health.setEngine(engine);
  return engine;
}

/** Aloneness for a kind with no page: a pause is not a departure there, so the only lonely end is the one the source
 *  reports, through `fire`. */
export function sourceDrivenAloneness(): AlonenessSource & { fire(): void } {
  let hook: (() => void) | null = null;
  return {
    onAlone(cb) { hook = cb; return () => { hook = null; }; },
    fire() { hook?.(); },
  };
}
