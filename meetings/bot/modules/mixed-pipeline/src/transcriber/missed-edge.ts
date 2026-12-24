/**
 * Audible audio that arrived while no turn was open. Only the segmenter's edge opens a turn, so one missed
 * edge would leave everything after it untranscribed: once enough has added up, the lane opens a turn itself.
 */

import { rms } from './audio-ring.js';
import { SAMPLE_RATE, SILENCE_PROMPT_RESET_MS, type LaneSettings } from './settings.js';

export class MissedEdge {
  private fromMs: number | null = null;
  private toMs = 0;
  private audibleMs = 0;
  /** Doubled each time a turn opened this way turned out to hold no speech. */
  private neededMs: number;

  constructor(private readonly settings: LaneSettings) { this.neededMs = settings.missedOpenMs; }

  /** One frame heard with no turn open. A real pause starts the count over: scattered noise never adds up. */
  hear(pcm: Float32Array, tsMs: number): void {
    if (rms(pcm) < this.settings.dropRms) return;
    if (this.fromMs === null || tsMs - this.toMs >= SILENCE_PROMPT_RESET_MS) { this.fromMs = tsMs; this.audibleMs = 0; }
    this.toMs = tsMs + (pcm.length / SAMPLE_RATE) * 1000;
    this.audibleMs += this.toMs - tsMs;
  }

  /** Where the missed turn starts and how much audible audio it has so far, or null while too little. */
  due(): { fromMs: number; audibleMs: number } | null {
    return this.fromMs === null || this.audibleMs < this.neededMs ? null : { fromMs: this.fromMs, audibleMs: this.audibleMs };
  }

  turnOpened(): void { this.fromMs = null; this.audibleMs = 0; }

  /** The segmenter opened a turn, so it works. */
  sourceSpoke(): void { this.neededMs = this.settings.missedOpenMs; }

  /** The turn opened here was noise. */
  wasNoise(): void { this.neededMs *= 2; }
}
