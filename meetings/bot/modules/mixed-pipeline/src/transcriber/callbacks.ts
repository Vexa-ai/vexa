/** What the host gives the mixed lane, and what the lane gives back. Types only. */

import type { TranscriptionResult } from '@vexa/transcribe-whisper';
import type { ClusterNameBinder, HintKind, TrackNamer } from '../naming/index.js';
import type { BoundaryEvent, BoundarySource } from '../turns/index.js';
import type { SuppressedSegment } from './hallucination-gate.js';

/** One published piece of transcript. */
export interface ChunkSegment {
  text: string;
  /** Audio time, ms: the same timebase as `feedAudio`'s `tsMs`. */
  startMs: number;
  endMs: number;
  language: string;
  /** Stable suffix; the host prefixes its session uid. The same id survives a rename. */
  segmentId: string;
}

export interface ChunkedTranscriberCallbacks {
  /** One speech-to-text round trip. Never two at once. */
  transcribe: (pcm: Float32Array, prompt?: string) => Promise<TranscriptionResult>;
  /** Newly confirmed segments and the speaker's surviving draft, as one bundle. They travel together: a
   *  confirm published with an empty draft deletes the client's draft, and the text vanishes for seconds. */
  publish: (speaker: string, confirmed: ChunkSegment[], pending: ChunkSegment[]) => void;
  /** Draft-only refresh of the open turn. */
  publishPending: (speaker: string, segments: ChunkSegment[]) => void;
  /** Drop a speaker's drafts: the turn closed or has another name now. */
  clearPending: (speaker: string) => void;
  /** Republish the same segment ids under a new name. */
  rename: (oldSpeaker: string, newSpeaker: string, segments: ChunkSegment[]) => void;
  /** Explicit language; skips the language-probability gate. */
  language?: string;
  /** Replace the cut source (default: the segmentation model). It gets the function to report boundaries to. */
  makeSegmenter?: (onBoundary: (ev: BoundaryEvent) => void) => Promise<BoundarySource>;
  log?: (msg: string) => void;
  /** A speech-to-text call failed, with the value it threw. The turn goes on; the host is told. */
  onError?: (fault: unknown) => void;
  /** A refused closing window is sent again after this delay, doubling per retry. Default 30000. */
  sttRetryBaseMs?: number;
  /** Retries before a refused closing window is recorded as missing. Default 3; 0 records it at once. */
  sttRetryMax?: number;
  /** Bound, in seconds, on all audio held for retry. Past it a refused window is recorded at once. Default 120. */
  sttRetryHoldSec?: number;
  /** A segment the hallucination gate refused to publish. */
  onSuppressed?: (s: SuppressedSegment) => void;
  /** The immediate fate of one hint: it named a turn as it arrived, or no turn overlapped it yet. A missed
   *  hint is still remembered and may name a later turn. */
  onHintOutcome?: (o: { name: string; kind: HintKind; tMs: number; outcome: 'matched' | 'missed' }) => void;
  /** Where turn edges come from: the segmentation model (the default), the transport, or the model until the
   *  transport speaks ('auto', the production setting). See `spine-switch.ts`. */
  turnSource?: 'pyannote' | 'csrc' | 'auto';
  /** How long 'auto' waits for a first transport transition. */
  turnSourceGraceMs?: number;
  /** The hint is the server's own verdict on who speaks (Jitsi's dominant speaker), not a tile that may light on
   *  noise (Teams). A segment that crosses a change of speaker is then split where the hint moved, and a short turn
   *  by a new name is a quick reply rather than a tile that flipped. Default off. */
  hintIsVerdict?: boolean;
  /** How far such a hint comes behind a speaker who took over without a pause; after a pause the sound says where
   *  they began. Default 1000. */
  hintCutLagMs?: number;
  /** The bot's own display name, so the namer never gives it to a person. */
  selfName?: string;
  /** Which turn source the lane runs on, and why it changed. */
  onObservation?: (o: TurnSourceObservation) => void;
  /** Replaces the wall clock, so a replay runs the lane from a tape's timestamps, in seconds. */
  clock?: LaneClock;
}

/** The lane's two wall-clock dependencies. */
export interface LaneClock {
  now(): number;
  /** Register the periodic heartbeat. Returns its canceller. */
  setHeartbeat(fn: () => void, everyMs: number): () => void;
}

export interface TurnSourceObservation {
  type: 'turn-source-armed' | 'turn-source-fallback';
  from: 'pyannote' | 'csrc';
  to: 'pyannote' | 'csrc';
  reason: 'transport-armed' | 'no-transport-signal' | 'transport-silent';
  tMs: number;
  detail?: Record<string, unknown>;
}

/** A stretch of captured audio that will never be transcribed, by capture time (epoch ms). */
export interface MissingRange {
  speakerName: string;
  startMs: number;
  endMs: number;
  reason: string;
}

/** What `stats()` returns. */
export interface LaneStats {
  commits: number;
  turns: number;
  queued: number;
  unresolved: number;
  suppressed: number;
  binder: ReturnType<ClusterNameBinder['stats']>;
  spine: 'pyannote' | 'csrc';
  contested: number;
  /** Turns without an owner, and those one track could be named for. */
  orphans: number;
  orphansContained: number;
  /** Segments split between speakers where the hint moved. */
  hintSplits: number;
  fragmentsNamedBySupport: number;
  tracks: ReturnType<TrackNamer['stats']>;
  sources: Record<string, unknown>;
}
