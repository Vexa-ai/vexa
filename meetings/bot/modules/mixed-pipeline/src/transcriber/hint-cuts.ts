/**
 * A platform hint as a turn edge. The segmenter misses a speaker who takes over without a pause, and their first
 * words then sit in the previous speaker's turn. Where the hint is the server's own verdict on who speaks
 * (`hintCutsTurns`), a hint for a new name cuts the open turn at the moment that speaker began.
 */

import type { ChunkedTranscriberCallbacks } from './callbacks.js';
import type { LaneSettings } from './settings.js';
import type { Turn } from './turn.js';

/** How far a hint arrives behind the speech it names. */
const HINT_LAG_MS = 250;

export class HintCuts {
  cuts = 0;
  private lastName: string | null = null;

  constructor(private readonly cb: ChunkedTranscriberCallbacks, private readonly settings: LaneSettings) {}

  /** A hint for `name` arrived at `tMs`: where it cuts `turn` and whose turn that was, or null. */
  cutFor(name: string, tMs: number, turn: Turn | null, upToLatest: (tMs: number) => number): { at: number; previous: string } | null {
    const previous = this.lastName;
    this.lastName = name;
    if (!this.cb.hintCutsTurns || !turn || !previous || previous === name) return null;
    const at = upToLatest(tMs - (this.cb.hintCutLagMs ?? HINT_LAG_MS));
    if (at < turn.t0 + this.settings.hintCutMinTurnMs) return null;
    this.cuts++;
    return { at, previous };
  }
}
