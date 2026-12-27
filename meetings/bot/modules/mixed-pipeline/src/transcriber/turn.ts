/**
 * A turn: one stretch of the mix that a turn source says belongs together, and everything the lane remembers
 * about it while it is confirmed, named and closed.
 */

import type { CutClock } from './audio-ring.js';
import type { ChunkSegment } from './callbacks.js';
import type { TimedText } from './output-gates.js';
import { PROVISIONAL_SPEAKER } from './settings.js';

export interface Turn {
  /** The turn's own segmentation id, and its name until it has a real one. */
  readonly clusterId: string;
  readonly turnId: number;
  readonly t0: number;
  /** Latest committed end. */
  t1: number;

  // ── confirming ──
  /** Audio is confirmed and published up to here. */
  confirmedUpToMs: number;
  /** Where the transcribed audio begins: before `t0` when the gap before the turn went with it. */
  readonly coverFromMs: number;
  /** Words of the recent passes, newest first, for the agreement between passes. */
  history: string[][];
  /** Counts confirmed segments; their ids are `turn:{turnId}:{seq}`. */
  seq: number;
  /** End of the last window sent. */
  lastSubmitEndMs: number;
  /** When a pass last produced text (wall clock). */
  lastVoicedWallMs: number;
  confirmedAny: boolean;
  /** The unconfirmed tail, and the name it was last published under. */
  pendingTail: ChunkSegment[];
  /** That tail as it was heard, and the window it was heard in: who said which part is asked when it is confirmed. */
  pendingHeard?: { heard: TimedText[]; windowStart: number; windowEnd: number };
  pendingName: string | null;
  /** Audio up to here goes to speech-to-text when the turn closes. Published times stop at `t1`. */
  contextEndMs?: number;
  /** Opened because a boundary was missed, not by a turn source. */
  readonly assumed?: boolean;

  // ── naming ──
  /** Set once the turn has a real name. */
  resolvedName: string | null;
  /** The turn is over and its name is final. */
  nameLocked?: boolean;
  /** Names a later hint must not give this turn. */
  blockedNames?: Set<string>;

  // ── what the transport says ──
  /** The transport's id for the speaker. When set, the track's name is the turn's name. */
  trackId?: string;
  /** Several sources were audible: the voices share the samples, so the turn has no name. */
  readonly contested?: boolean;
  /** Every track audible inside the span. Undefined: the transport never said, which is not "nobody". */
  spanTracks?: string[];
  /** Audio up to here belongs to the open turn. Undefined: everything up to the newest frame does. */
  edgeMs?: number;
  /** Counted as a turn without an owner. */
  orphanCounted?: boolean;

  // ── a closing window speech-to-text refused ──
  /** The audio that was sent, so a retry sends the same even after the ring has moved on. */
  heldPcm?: Float32Array;
  /** Where that audio lies in time. */
  heldClock?: CutClock;
  closeFailures?: number;
}

export interface OpenItem {
  kind: 'open';
  t0: number;
  segId: string;
  trackId?: string;
  contested?: boolean;
  assumed?: boolean;
}

export interface CloseItem { kind: 'close'; t1: number; contextPadMs?: number }

/** What waits on the lane's one queue. A tick sends the open turn again. */
export type QueueItem = OpenItem | CloseItem | { kind: 'tick' };

/** The name a loss is recorded under. */
export const speakerOf = (turn: Turn): string => turn.resolvedName ?? turn.pendingName ?? PROVISIONAL_SPEAKER;
