/**
 * Keeps a mix whole in time. The mixed lane tells the time by counting samples, so sound that never came would move every
 * word before it. Here the time a source left out becomes silence, up to the start of the next frame.
 */
const SAMPLES_PER_MS = 16;
const CHUNK_MS = 100;

/** A difference up to this is an unsteady clock, not a pause: silence cut into speech would be heard as a click. */
export const JITTER_MS = 40;

/** At most this much silence for one pause. The lane looks at the last ten seconds; once they are all silent, time may
 *  jump without moving a word. */
export const LONGEST_FILL_MS = 12_000;

export function createMixClock(feed: (pcm: Float32Array, tsMs: number) => void): (pcm: Float32Array, tsMs: number) => void {
  /** Just past the last sample the lane was given, by the samples it counted. */
  let fedToMs: number | undefined;
  return (pcm, tsMs) => {
    if (fedToMs === undefined) fedToMs = tsMs;
    if (tsMs - fedToMs > JITTER_MS) {
      const until = Math.min(tsMs, fedToMs + LONGEST_FILL_MS);
      for (let at = fedToMs; at < until; at += CHUNK_MS) {
        feed(new Float32Array(Math.round(Math.min(CHUNK_MS, until - at) * SAMPLES_PER_MS)), at);
      }
      fedToMs = tsMs;
    }
    feed(pcm, tsMs);
    fedToMs += pcm.length / SAMPLES_PER_MS;
  };
}
