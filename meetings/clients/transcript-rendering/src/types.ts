/**
 * Minimal segment interface required by the rendering pipeline.
 * Consumers extend this with their own fields — extra properties pass through untouched.
 */
export interface TranscriptSegment {
  text: string;
  speaker?: string;
  /** ISO 8601; a time with no zone is read as UTC (see `parseUTCTimestamp`). */
  absolute_start_time: string;
  /** May be missing or null on a segment that is still open; the start time then stands for it. */
  absolute_end_time?: string | null;
  completed?: boolean;
  /** Stable segment identity (e.g., "speakerA:3" or "inject-0-10.5") */
  segment_id?: string;
  /** Relative start time in seconds (used by grouping) */
  start_time?: number;
  /** Relative end time in seconds (used by grouping) */
  end_time?: number;
  /** ISO timestamp of last update */
  updated_at?: string;
}

/**
 * A group of consecutive segments merged together (e.g., by speaker).
 */
export interface SegmentGroup<T extends TranscriptSegment = TranscriptSegment> {
  /** Grouping key (e.g., speaker name) */
  key: string;
  /** ISO absolute timestamp of the first segment */
  startTime: string;
  /** ISO absolute timestamp of the last segment */
  endTime: string;
  /** Relative start time in seconds */
  startTimeSeconds: number;
  /** Relative end time in seconds */
  endTimeSeconds: number;
  /** Combined text from all segments in the group */
  combinedText: string;
  /** Original segments that make up this group */
  segments: T[];
}

/**
 * Mutable state container for the two-map transcript model.
 *
 * - `confirmed`: segments keyed by segment_id (or absolute_start_time fallback).
 *   Each confirmed segment upserts by key; `retractSegments` removes one by id.
 * - `pendingBySpeaker`: per-speaker array of draft segments, fully replaced on
 *   each WebSocket tick for that speaker.
 *
 * Passed to `bootstrapConfirmed`, `applyTranscriptTick`, `retractSegments` and
 * `recomputeTranscripts`.
 */
export interface TranscriptState<T extends TranscriptSegment = TranscriptSegment> {
  confirmed: Map<string, T>;
  pendingBySpeaker: Map<string, T[]>;
}

/**
 * Configuration for segment grouping.
 */
export interface GroupingOptions {
  /**
   * Returns the grouping key for a segment.
   * Consecutive segments with the same key are grouped together.
   * Default: groups by speaker.
   */
  getGroupKey?: (segment: TranscriptSegment) => string;
  /**
   * Maximum characters in a single group's combined text before splitting.
   * Default: 512
   */
  maxCharsPerGroup?: number;
}
