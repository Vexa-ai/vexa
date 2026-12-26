/**
 * Where a speaker began whom the platform's verdict names. Jitsi's server compares everybody's sound over the last
 * second, every 300 ms, and moves its dominant speaker when somebody new outweighs the one before. So the hint always
 * comes late: by some 0.3 s after a long silence, by more than a second when the one before had only just stopped. No
 * fixed lag says when the speaker changed.
 *
 * The sound does. People change over in a pause, so the change is put into the longest pause that the hint can be the
 * answer to. Where nobody paused, it is `noPauseLagMs` before the hint.
 */

import { rms, type AudioRing } from './audio-ring.js';

/** The longest a hint comes behind the voice it names: the second that is weighed, the server's own interval, the way
 *  to the page and the poll there. */
const REACH_MS = 1500;
/** Less speech than this moves no verdict. */
const SOONEST_MS = 200;
const STEP_MS = 20;
/** Shorter ones are inside words. */
const MIN_PAUSE_MS = 160;
/** A pause is this much quieter than the loudest sound within reach: a room is never silent. */
const PAUSE_SHARE = 0.1;

/** When the speaker began whose hint came at `hintMs`, and no earlier than `notBeforeMs`. `quietRms`: a level that is
 *  no speech in any case. */
export function verdictStart(ring: AudioRing, hintMs: number, notBeforeMs: number, quietRms: number, noPauseLagMs: number): number {
  const from = Math.max(hintMs - REACH_MS, notBeforeMs);
  // Sound that was never captured was silence: the ring has nothing there.
  const levels: number[] = [];
  for (let at = from; at + STEP_MS <= hintMs - SOONEST_MS; at += STEP_MS) levels.push(rms(ring.cut(at, at + STEP_MS)));
  const quiet = levels.reduce((most, level) => Math.max(most, level * PAUSE_SHARE), quietRms);
  let pause = { at: 0, steps: 0 };
  for (let i = 0, steps = 0; i < levels.length; i++) {
    steps = levels[i] <= quiet ? steps + 1 : 0;
    if (steps > pause.steps) pause = { at: i - steps + 1, steps };
  }
  if (pause.steps * STEP_MS < MIN_PAUSE_MS) return Math.max(notBeforeMs, hintMs - noPauseLagMs);
  // Its middle: a decoder's word times reach into the pause from both sides.
  return from + (pause.at + pause.steps / 2) * STEP_MS;
}
