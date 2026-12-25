/**
 * What every transcription lane offers the capture side: where audio frames and naming evidence enter, and where the
 * audio it never transcribed is read back.
 *
 * The orchestrator sees only start and stop (the Pipeline port); the capture bridge holds this wider view.
 */
import type { LaneLevels, MissingRange } from '@vexa/gmeet-pipeline';
import type { TransportEvent } from '@vexa/mixed-pipeline';
import type { TranscriptionResult } from '@vexa/transcribe-whisper';
import type { Pipeline } from '../orchestrator/ports.js';
import type { LaneHint } from './language.js';

export type { LaneLevels, MissingRange };

/** How loud the call was, for the meeting's last event: the middle and the 10th percentile of the RMS of the
 *  frames at or above the silence level, and the seconds of finals whose text the speech client cut as placed
 *  over silence; for the call and per speaker lane (`ch-<channel>`). Numbers only: no audio, no words, no names. */
export interface AudioLevels {
  activeRmsP50: number;
  activeRmsP10: number;
  overSilenceSec: number;
  lanes: LaneLevels[];
}

/** transcription.v1 round-trip — real adapter = TranscriptionClient.transcribe; L2/L3 = a mock. The lane
 *  supplies only audio + prompt; the closure carries the live transcription-language setting. */
export type Transcribe = (pcm: Float32Array, prompt?: string, hint?: LaneHint) => Promise<TranscriptionResult>;

/** Cumulative hint-hop counters (the C1 instrument): how many hints crossed into the
 *  pipeline, and their instantaneous binder outcome. Printed on the bridge's periodic
 *  counter line so a name lost between the page and the transcript names its hop. */
export interface HintCounters {
  received: number;
  matched: number;
  missed: number;
}

/** The Pipeline port extended with the capture entry the bridge pumps frames into. The
 *  orchestrator only sees start/stop; the capture bridge holds the BotPipeline to feedAudio. */
export interface BotPipeline extends Pipeline {
  /** One gmeet capture.v1 frame: CHANNEL index + glow NAME (undefined ⇒ no single glow now). */
  feedAudio(channel: number, glowName: string | undefined, pcm: Float32Array, tsMs: number): void;
  /** Throw away what is held of a channel, unsent and unpublished, as its speaker asked. Only a lane whose channels
   *  are one person each can. */
  forget?(channel: number): void;
  /** One mixed (Zoom/Teams) capture.v1 frame: a single mixed PCM stream, named downstream. */
  feedMixedAudio(pcm: Float32Array, tsMs: number): void;
  /** A mixed-lane "who is lit" hint (platform active-speaker), windowed by the namer.
   *  CLOCK CONTRACT: tMs MUST be epoch ms — the same domain as feedMixedAudio's tsMs —
   *  or no hint window can ever overlap a speech turn (the bridge guards this). The
   *  platform's hint KIND is bound at wiring time (hintKindForPlatform), not per call. */
  recordHint(name: string, tMs: number, isEnd?: boolean): void;
  /** A mixed-lane TRANSPORT edge: the RTP mixer said a contributing source became (in)audible.
   *  Deliberately NOT recordHint — it carries no name and must never reach the name binder. It is
   *  the turn SPINE: `csrc` is a stable per-meeting identity, `tMs` is epoch (the bridge guards it). */
  recordTransportEvent?(ev: TransportEvent): void;
  /** A mixed-lane caption AUTHOR (Teams' own ASR) — name evidence for a transport track, never a
   *  turn edge. Absent on platforms/tenants with no captions. */
  recordCaptionName?(name: string, tMs: number): void;
  /** A mixed-lane ROSTER display name — who is in the meeting. Never a turn edge and never a hint:
   *  a roster name says nothing about when anyone spoke. It is the only way to name a participant
   *  whose tile never lights, which on the m30 fixture was one of the two people in the room. */
  recordRosterName?(name: string, tMs?: number): void;
  /** How much of the roster the producer could read (seen vs named) — the completeness premise
   *  the namer's elimination rule depends on. */
  recordRosterCoverage?(named: number, participants: number, tMs?: number): void;
  /** Mixed lane only: the cumulative hint-hop counters (undefined on the gmeet lane). */
  readonly hintCounters?: HintCounters;
  /** Every stretch of captured audio the lane will never transcribe (a window the STT refused past
   *  its retries, the held-audio bound, a lane closed with audio still owed), by capture time in
   *  epoch ms. Read after stop() for the terminal lifecycle event — a loss is a recorded gap in the
   *  meeting, never silent. */
  missingRanges?(): MissingRange[];
  /** One line on where the captured audio went so far (seconds sent, skipped, lost; loudest level). */
  coverageLine?(): string;
  /** How loud the call was (see AudioLevels). Read after stop() for the terminal lifecycle event. */
  audioLevels?(): AudioLevels | undefined;
}
