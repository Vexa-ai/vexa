/**
 * One run of the machine as types: what it is given, how it may be bounded, and what it ends in.
 * The phases (reachability-gate, join-phase, active-phase, teardown) and the machine share these.
 */
import type { BotStatus, CompletionReason, LifecycleEvent } from '../config/index.js';
import type {
  JoinDriver, JoinEvidenceBuilder, Pipeline, LifecycleSink, ActsSource, AlonenessSource, RecordingSink,
  ControlPlaneProbe,
} from './ports.js';

export interface OrchestratorDeps {
  lifecycle: LifecycleSink;
  join: JoinDriver;
  /** What a join that did not end in admission says about itself. */
  evidence: JoinEvidenceBuilder;
  pipeline: Pipeline;
  acts: ActsSource;
  aloneness: AlonenessSource;
  /** The core only closes it. */
  recording?: RecordingSink;
  /** The second control-plane channel (redis), asked only when the first report cannot be delivered.
   *  Absent means reachable: a channel that cannot be probed never refuses a join. */
  reachability?: ControlPlaneProbe;
  /** What degraded the meeting without ending it (speech-to-text faults, audio never transcribed), and how
   *  loud the call was. Asked once, when a terminal event is built, and merged onto it, so that an empty
   *  transcript does not read like a silent room. Returns undefined when there is nothing of either. A fault in
   *  it is ignored. */
  degraded?: () => Record<string, unknown> | undefined;
  /** Who was in the meeting and when they were shown speaking (retained-context.ts). Asked once, when a
   *  terminal event is built. A fault in it is ignored. */
  retainedContext?: () => Pick<LifecycleEvent, 'retained_context'> | undefined;
  /** The cluster node this bot runs on; reported in `join_evidence` so a retry can go elsewhere. */
  nodeName?: string;
  /** Upload one screenshot of a failed join and resolve with its stored key. Must settle quickly: it
   *  delays the terminal report by at most its own bound. A fault in it is ignored. */
  failureScreenshot?: () => Promise<string | undefined>;
  /** The bot's own recent console lines, read once when a `failed` terminal is built and attached as
   *  `bot_logs`. A clean `completed` carries none. A fault in it is ignored. */
  logTail?: () => string[] | undefined;
  /** The clock that stamps each lifecycle event, once, before any delivery retry. */
  now?: () => string;
}

export interface RunOptions {
  /** A hard cap on the active phase in ms; ends the meeting `max_bot_time_exceeded`. 0 is off. */
  maxActiveMs?: number;
  /** Called once when the meeting turns active, so no lobby wait counts against a deadline. */
  onActive?: () => void;
}

export interface MeetingResult {
  exitCode: number;
  status: BotStatus;
  completionReason?: CompletionReason;
}

/** A promise with its resolver, resolved at most once. `settled` says whether it was. */
export interface Deferred<T> { promise: Promise<T>; resolve(value: T): void; settled(): boolean }
