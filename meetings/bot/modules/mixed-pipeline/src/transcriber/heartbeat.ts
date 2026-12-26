/**
 * What the lane does next, decided once a second. A pure function, so a replay on a tape's clock takes the same
 * branches in the same order as a live meeting.
 */

import type { LaneSettings } from './settings.js';
import type { Turn } from './turn.js';

export const HEARTBEAT_MS = 1000;

export type HeartbeatAction =
  | 'none'
  | 'drain'         // work is queued and nothing is draining it
  | 'tick'          // send the open turn again
  | 'open-missed'   // no turn is open: open one if a boundary was missed
  | 'roll'          // close the open turn and open its successor at the same instant, on the same track
  | 'drop-noise';   // close a turn that was opened for a missed boundary and never held a word

export interface LaneState {
  pumping: boolean;
  queued: number;
  /** A refused closing window is due to be sent again. */
  retryDue: boolean;
  turn: Turn | null;
  latestAudioMs: number;
  nowMs: number;
}

/**
 * The first rule that holds:
 *
 *   draining already                                     none
 *   items are queued                                     drain
 *   a retry is due                                       tick
 *   no turn is open                                      open-missed
 *   on a track, a draft, unconfirmed > provisionalCutMs  roll: a monologue confirms on a cadence
 *   unconfirmed > turnMaxMs                              roll: the window must fit speech-to-text
 *   a draft without new text for confirmTtlMs            roll: commit it
 *   new audio ≥ submitTickMs                             tick
 *
 * A roll always reopens. No turn source said the speaker stopped, and under unbroken speech the next edge
 * may be minutes away: everything until then would go untranscribed.
 */
export function nextAction({ pumping, queued, retryDue, turn, latestAudioMs, nowMs }: LaneState, settings: LaneSettings): HeartbeatAction {
  if (pumping) return 'none';
  if (queued > 0) return 'drain';
  if (retryDue) return 'tick';
  if (!turn) return 'open-missed';
  const unconfirmedMs = latestAudioMs - turn.confirmedUpToMs;
  const drafted = turn.pendingTail.length > 0;
  if (turn.trackId && drafted && unconfirmedMs > settings.provisionalCutMs) return 'roll';
  if (unconfirmedMs > settings.turnMaxMs) return turn.assumed && !turn.confirmedAny && !drafted ? 'drop-noise' : 'roll';
  if (drafted && nowMs - turn.lastVoicedWallMs > settings.confirmTtlMs) return 'roll';
  return latestAudioMs - Math.max(turn.lastSubmitEndMs, turn.confirmedUpToMs) >= settings.submitTickMs ? 'tick' : 'none';
}
