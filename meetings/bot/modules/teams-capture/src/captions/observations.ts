/**
 * The caption event, the availability reports, the health snapshot.
 *
 * Captions can fail to switch on, vanish mid-meeting or be forbidden by the organisation, so each
 * change of availability is a typed report. A consumer can then tell captions that said nothing
 * apart from captions that were never there.
 */

/** One caption entry as Teams attributed it. Diagnostic: not a transcript segment, not a hint. */
export interface TeamsCaptionEvent {
  speaker: string;
  text: string;
  /** Epoch ms at emission. */
  tMs: number;
  /** true: the entry stopped changing. false: flushed while still being refined, at destroy or when the renderer went away. */
  stable: boolean;
}

/** Captions are live: `captions-active` the first time, `captions-recovered` after a loss or an absence. */
export interface TeamsCaptionsActiveObservation {
  type: 'captions-active' | 'captions-recovered';
  platform: 'teams';
  signal: 'closed-caption';
  wrapperSelector: string;
  authorSelector: string | null;
  textSelector: string | null;
  /** Times captions have dropped out so far (0 on first activation). */
  losses: number;
  tMs: number;
}

/** Captions were live and are gone. The speaker watcher is not affected. */
export interface TeamsCaptionsLostObservation {
  type: 'captions-lost';
  platform: 'teams';
  signal: 'closed-caption';
  reason: 'renderer-lost';
  /** Matches per wrapper selector; all zero means the wrapper was renamed or removed. */
  candidates: Array<{ sel: string; count: number }>;
  /** Captions emitted before the loss. */
  emitted: number;
  tMs: number;
}

/** No caption renderer appeared within the detection window: captions are off, or every selector is stale. */
export interface TeamsCaptionsAbsentObservation {
  type: 'captions-absent';
  platform: 'teams';
  signal: 'closed-caption';
  reason: 'renderer-missing';
  candidates: Array<{ sel: string; count: number }>;
  tMs: number;
}

/** An entry had text but no usable speaker; it was withheld. Carries no caption text. */
export interface TeamsCaptionSpeakerUnresolvedObservation {
  type: 'caption-speaker-unresolved';
  platform: 'teams';
  signal: 'closed-caption';
  reason: 'author-empty' | 'author-not-name-shaped';
  tMs: number;
}

export type TeamsCaptionObservation =
  | TeamsCaptionsActiveObservation
  | TeamsCaptionsLostObservation
  | TeamsCaptionsAbsentObservation
  | TeamsCaptionSpeakerUnresolvedObservation;

/** Coverage and liveness of the caption signal. */
export interface TeamsCaptionsHealth {
  /** A caption renderer is matched right now. */
  present: boolean;
  /** Times the renderer went away after being live. */
  losses: number;
  /** Times it came back. */
  recoveries: number;
  /** The wrapper selector that matched, or null if none ever has. */
  wrapperSelector: string | null;
  /** Author and text elements on the last scan; unequal counts mean pairing is at risk. */
  authors: number;
  texts: number;
  /** Caption events emitted. */
  emitted: number;
  /** Entries withheld because the speaker did not resolve. */
  unresolved: number;
  /** Entries dropped because Teams attributed them to the local participant. */
  self: number;
  /** Epoch ms of the last emitted caption, or null. */
  lastCaptionAtMs: number | null;
}
