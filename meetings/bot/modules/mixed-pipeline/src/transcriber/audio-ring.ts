/** The last two minutes of the mix by audio time. Frames go in; exact spans are cut out, even after the fact. */

import { RING_MS, SAMPLE_RATE } from './settings.js';

const durationMs = (pcm: Float32Array): number => (pcm.length / SAMPLE_RATE) * 1000;
const samplesIn = (ms: number): number => Math.round((ms / 1000) * SAMPLE_RATE);

export class AudioRing {
  /** Audio time of the first frame ever pushed. */
  firstAudioMs: number | null = null;
  /** Audio time just past the newest frame; 0 before the first. */
  latestAudioMs = 0;
  private frames: { pcm: Float32Array; tMs: number }[] = [];
  private heldMs = 0;

  push(pcm: Float32Array, tMs: number): void {
    this.firstAudioMs ??= tMs;
    this.latestAudioMs = Math.max(this.latestAudioMs, tMs + durationMs(pcm));
    this.frames.push({ pcm, tMs });
    this.heldMs += durationMs(pcm);
    while (this.frames.length > 0 && this.heldMs > RING_MS) this.heldMs -= durationMs(this.frames.shift()!.pcm);
  }

  /** Audio time of the oldest frame still held. */
  get heldFromMs(): number | undefined { return this.frames[0]?.tMs; }

  /** `tMs`, but no later than the newest audio. */
  upToLatest(tMs: number): number { return Math.min(tMs, this.latestAudioMs || tMs); }

  /** The audio time of what lies `ms` into a cut from `t0`: later than `t0 + ms` when silence before it was never
   *  captured. */
  timeInCut(t0: number, ms: number): number {
    let left = ms;
    for (const { pcm, tMs } of this.frames) {
      const from = Math.max(t0, tMs);
      const held = tMs + durationMs(pcm) - from;
      if (held <= 0) continue;
      if (left <= held) return from + left;
      left -= held;
    }
    return t0 + ms;
  }

  /** The samples of `[t0, t1)`. What the ring no longer holds is missing from the result, not padded. */
  cut(t0: number, t1: number): Float32Array {
    const parts: Float32Array[] = [];
    for (const { pcm, tMs } of this.frames) {
      if (tMs + durationMs(pcm) <= t0) continue;
      if (tMs >= t1) break;
      const from = Math.max(0, samplesIn(t0 - tMs));
      const to = Math.min(pcm.length, samplesIn(t1 - tMs));
      if (to > from) parts.push(pcm.subarray(from, to));
    }
    const out = new Float32Array(parts.reduce((total, part) => total + part.length, 0));
    let offset = 0;
    for (const part of parts) { out.set(part, offset); offset += part.length; }
    return out;
  }
}

/** Root mean square; 0 for no samples. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
