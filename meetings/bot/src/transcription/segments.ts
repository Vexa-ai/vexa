/**
 * Turns each lane's segment into the bot's transcript.v1 segment: one place where times become absolute and an
 * unnamed speaker becomes blank.
 */
import type { TranscriptSink as LaneTranscriptSink, TranscriptSegment as LaneSegment } from '@vexa/gmeet-pipeline';
import type { ChunkSegment, TeamsCsrcTranscriptSegment } from '@vexa/mixed-pipeline';
import type { TranscriptSegment } from '../config/index.js';
import type { TranscriptSink } from '../orchestrator/ports.js';

/** The lanes time every segment on the WALL CLOCK: `start`/`end` are epoch seconds (windowStartMs/1000).
 *  Stamp the canonical ISO `absolute_start_time` HERE, at the single producer chokepoint, so every
 *  consumer (dashboard renderer, meeting-api transcript read) uses it DIRECTLY. Downstream must never
 *  re-derive it from `start`: a relative-offset assumption (meeting_start + start) put timestamps ~56
 *  years in the future. We own the producer, so we emit the truth once. */
const isoFromEpochSeconds = (s: number | undefined): string | undefined =>
  typeof s === "number" && Number.isFinite(s) && s > 0 ? new Date(s * 1000).toISOString() : undefined;

/**
 * Labels that name NOBODY, in every spelling the lane produces: the provisional segmentation id,
 * the word the lane publishes it as, and the stable letter a distinct-but-unnamed transport track
 * carries. All three are INTERNAL — they are how the lane talks to itself about a refusal.
 */
const UNATTRIBUTED_LABEL = /^(?:seg_\d+|Speaker|Speaker [A-Z]+)$/;

/**
 * What a viewer sees when we could not name the speaker: NOTHING.
 *
 * A row labelled "Speaker" advertises a failed claim —
 * it is the product telling the customer, in the customer's own transcript, that it tried and
 * missed. A blank simply reads as continuation of the passage. The refusal has not been hidden: the
 * track identity survives in `speaker_key`, and WHY the lane refused lives in the observations
 * sidecar beside the tape. What changes is that the failure stops being addressed to the customer.
 *
 * This is the one place the mapping happens. The lane keeps its internal labels, so the replay
 * harness and every score built on it keep counting refusals exactly as before rather than going
 * blind the moment the display string changed.
 */
function displaySpeaker(internal: string): string {
  return UNATTRIBUTED_LABEL.test(internal) ? '' : internal;
}

/** The lane segments are the SEALED transcript.v1 view — structurally identical to the bot's
 *  contracts.ts TranscriptSegment (same SSOT schema). Map defensively so a future drift in
 *  either view is a compile error here, not a silent wire mismatch. */
function toBotSegment(seg: LaneSegment): TranscriptSegment {
  return {
    segment_id: seg.segment_id,
    // The gmeet lane publishes the same 'Speaker' placeholder for an unnamed channel, and it
    // reaches the same dashboard — so it gets the same treatment. One rule, both lanes.
    speaker: displaySpeaker(seg.speaker ?? ''),
    speaker_key: seg.speaker_key,
    text: seg.text,
    start: seg.start,
    end: seg.end,
    language: seg.language ?? undefined,
    completed: seg.completed,
    absolute_start_time: seg.absolute_start_time ?? isoFromEpochSeconds(seg.start),
    absolute_end_time: seg.absolute_end_time ?? isoFromEpochSeconds(seg.end),
    source: seg.source,
    confidence: seg.confidence,
    words: seg.words,
  };
}

/**
 * The sink ADAPTER — the load-bearing reconciliation. The lane emits via `segment` (confirmed),
 * `draft` (live partial, completed:false), and `finalize` (session end). Content goes to
 * `publish(segment)`; empty drafts withdraw their exact pending ID through `retract`. The
 * transcript.v1 egress carries `completed` to distinguish confirmed from draft. `finalize` is a
 * no-op at this seam (the bot signals end-of-session via lifecycle.v1, not the transcript stream).
 * publish() is async; the lane's sink methods are sync fire-and-forget, so we swallow + log a
 * rejection rather than letting it escape the lane's emit path.
 */
export function laneSink(sink: TranscriptSink, onError?: (e: unknown) => void): LaneTranscriptSink {
  const forward = (seg: LaneSegment): void => {
    const operation = seg.completed === false && !seg.text.trim()
      ? sink.retract?.([seg.segment_id])
      : sink.publish(toBotSegment(seg));
    void operation?.catch((e) => {
      (onError ?? ((err) => console.error(`[bot] pipeline: transcript publish rejected: ${String(err)}`)))(e);
    });
  };
  return {
    segment: forward,
    draft: forward,
    finalize() { /* session end is a lifecycle.v1 concern, not a transcript.v1 segment */ },
  };
}

/** A ChunkSegment (mixed lane) → the bot's transcript.v1 segment. The mixed lane publishes
 *  per-speaker bundles (confirmed + pending); we map each to a segment carrying `speaker` and
 *  `completed`. Audio-time is ms there → seconds here (transcript.v1 timing is seconds).
 *
 *  Stamp the canonical ISO `absolute_start_time` HERE, exactly as `toBotSegment` does for the
 *  gmeet lane — the mixed lane's `startMs`/`endMs` are epoch milliseconds (wall clock), so
 *  `startMs/1000` is epoch seconds. Without it the live `:mutable` bundle carries a null
 *  absolute_start_time and the dashboard renderer SKIPS every pending draft (it keys on absolute
 *  time), so Teams/Zoom transcripts only appeared after a reload (the REST read re-derives it). */
export function chunkToBotSegment(speaker: string, c: ChunkSegment, completed: boolean): TranscriptSegment {
  return {
    segment_id: c.segmentId,
    speaker: displaySpeaker(speaker),
    speaker_key: c.segmentId,
    text: c.text,
    start: c.startMs / 1000,
    end: c.endMs / 1000,
    language: c.language,
    completed,
    absolute_start_time: isoFromEpochSeconds(c.startMs / 1000),
    absolute_end_time: isoFromEpochSeconds(c.endMs / 1000),
    source: 'merged',
  };
}

/** A CSRC-owned Teams row -> transcript.v1. `speaker_key` is the stable transport identity,
 * deliberately independent of the changing Whisper window/segment id, so a late proven name
 * repaints ordinary upserts without splitting one human into multiple transcript speakers. */
export function teamsToBotSegment(segment: TeamsCsrcTranscriptSegment): TranscriptSegment {
  return {
    segment_id: segment.segmentId,
    speaker: displaySpeaker(segment.speaker),
    speaker_key: `csrc:${segment.csrc}`,
    text: segment.text,
    start: segment.startMs / 1000,
    end: segment.endMs / 1000,
    language: segment.language,
    completed: segment.completed,
    absolute_start_time: isoFromEpochSeconds(segment.startMs / 1000),
    absolute_end_time: isoFromEpochSeconds(segment.endMs / 1000),
    source: 'merged',
  };
}
