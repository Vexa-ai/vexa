/**
 * The vocabulary of the watcher's reports about itself, and the health snapshot.
 *
 * These are diagnostics. None carries page text or a tile id, and only the two roster reports
 * carry a name or a count of names. A consumer must never turn one into a speaker hint.
 */
import type { TeamsSpeakingIndicator } from './indicators.js';

/** A turn started or ended on a tile whose name did not resolve; the hint was withheld. */
export interface TeamsNameUnresolvedObservation {
  type: 'name-unresolved';
  platform: 'teams';
  signal: 'dom-outline';
  reason: 'resolver-empty';
  edge: 'start' | 'end';
  tMs: number;
}

/** A tile was found without the voice-level outline, so it can never produce a hint. Once per tile. */
export interface TeamsSignalAbsentObservation {
  type: 'signal-absent';
  platform: 'teams';
  signal: 'dom-outline';
  reason: 'outline-missing';
  tMs: number;
}

/** A tile entered the speaking state, and which indicator said so. */
export interface TeamsIndicatorFiredObservation {
  type: 'indicator-fired';
  platform: 'teams';
  signal: 'dom-outline';
  indicator: TeamsSpeakingIndicator;
  /** Bounded, sanitized class token; only for `class-token-delta`. */
  detail?: string;
  tMs: number;
}

/** Tiles are observable and nobody has entered the speaking state for a whole window: the
 *  watcher is producing nothing. Once per window. */
export interface TeamsIndicatorSilentObservation {
  type: 'indicator-silent';
  platform: 'teams';
  signal: 'dom-outline';
  reason: 'no-speaking-transition-in-window';
  found: number;
  observable: number;
  windowMs: number;
  tMs: number;
}

/**
 * A name the roster shows: someone who is in the meeting, speaking or not.
 *
 * It says nothing about time, so it is not a hint. It lets a consumer name the one remaining
 * voice when everyone else is accounted for. Sent for the first few scans a name appears in.
 */
export interface TeamsRosterNameObservation {
  type: 'roster-name';
  platform: 'teams';
  /** Exactly as shown, any " (Unverified)" suffix included. */
  name: string;
  /** Which scan produced it (1-based), so a consumer can require several sightings. */
  scan: number;
  tMs: number;
}

/** How much of the roster this scan could read. Four people seen and two named is a roster of
 *  four with two missing, not a roster of two. */
export interface TeamsRosterCoverageObservation {
  type: 'roster-coverage';
  platform: 'teams';
  /** Participants this scan matched, the bot excluded. */
  participants: number;
  /** Of those, how many resolved a name. */
  named: number;
  tMs: number;
}

/** One scan's head count. Unlike `roster-coverage`, which is reported on change, it is delivered on
 *  every scan: a consumer deciding on it must tell an unchanged room from a scan loop that died. */
export interface TeamsRosterScan {
  /** Participants this scan matched, the bot excluded. */
  participants: number;
  /** Of those, how many resolved a name. */
  named: number;
  /** Whether a surface was recognised as the bot's own. False means one of the unnamed surfaces may
   *  be the bot itself. */
  selfSeen: boolean;
  /** Surfaces, the bot's own excluded, on which the page could show somebody speaking. None means that nobody is
   *  seen speaking whoever speaks. */
  observable: number;
}

/** The watcher has no way to name anybody: no observable tile, no roster name. Once per window. */
export interface TeamsNameSourcesAbsentObservation {
  type: 'name-sources-absent';
  platform: 'teams';
  tiles: number;
  observable: number;
  rosterPanelNames: number;
  /** Distinct names any part of the page has yielded this session. */
  namesKnown: number;
  windowMs: number;
  tMs: number;
}

export type TeamsProducerObservation =
  | TeamsNameUnresolvedObservation
  | TeamsSignalAbsentObservation
  | TeamsIndicatorFiredObservation
  | TeamsIndicatorSilentObservation
  | TeamsRosterNameObservation
  | TeamsRosterCoverageObservation
  | TeamsNameSourcesAbsentObservation;

/** Coverage and liveness of the speaker signal, for a caller that wants to show it. */
export interface TeamsSpeakerHealth {
  /** Participants found on the last scan. */
  found: number;
  /** Of those, how many carry the voice-level outline. */
  observable: number;
  /** Observed participants whose name resolved. */
  named: number;
  /** Observed participants whose name is still unresolved. */
  nameUnresolved: number;
  /** Times any tile entered the speaking state. */
  transitions: number;
  /** Distinct names the roster has shown. */
  roster: number;
}
