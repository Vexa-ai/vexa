/** The last two minutes of the mix by audio time. Frames go in; exact spans are cut out, even after the fact. */

import { RING_MS, SAMPLE_RATE } from './settings.js';

const durationMs = (pcm: Float32Array): number => (pcm.length / SAMPLE_RATE) * 1000;
const samplesIn = (ms: number): number => Math.round((ms / 1000) * SAMPLE_RATE);

/** A frame this much later than the sound before it follows a hole. */
const HOLE_MS = 50;
/** Speech-to-text places a word this exactly: a word that ends this little past a hole ended before it. */
const EDGE_MS = 100;

/**
 * Where the sound of one cut lies in audio time. Silence is not captured, so a cut can have holes: what follows one
 * lies later than its place in the cut says. A place is counted in ms from the first sample of the cut.
 */
export class CutClock {
  /** Each hole: its place, and how much later than its place the sound after it lies. */
  private readonly holes: { place: number; lateMs: number }[] = [];

  /** `parts` are the stretches of sound of a cut from `startMs`, in order. */
  constructor(private readonly startMs: number, parts: { tMs: number; ms: number }[]) {
    let place = 0;
    for (const { tMs, ms } of parts) {
      const lateMs = tMs - startMs - place;
      if (Math.abs(lateMs - (this.holes.at(-1)?.lateMs ?? 0)) >= HOLE_MS) this.holes.push({ place, lateMs });
      place += ms;
    }
  }

  /** The audio time where a stretch that ends at `place` ends. */
  endAt(place: number): number { return this.startMs + place + this.lateAt(Math.max(0, place - EDGE_MS)); }

  /** The audio time where a stretch that starts at `place` starts. */
  startAt(place: number): number { return this.startMs + place + this.lateAt(place + EDGE_MS); }

  /** The place of the sound of `tMs`; for a time in a hole, the place of the hole. */
  placeOf(tMs: number): number {
    const at = tMs - this.startMs;
    let lateMs = 0;
    for (const hole of this.holes) {
      if (at < hole.place + hole.lateMs) return Math.min(at - lateMs, hole.place);
      lateMs = hole.lateMs;
    }
    return at - lateMs;
  }

  /** A span of speech-to-text's answer, whose seconds count the sound of the cut, with seconds of audio time since the
   *  start of the cut instead. A cut without holes, or a span without a time, keeps every number as it came. */
  inAudioTime<T extends { start: number; end: number }>(span: T): T {
    const { start, end } = span;
    if (this.holes.length === 0 || typeof start !== 'number') return span;
    const startMs = this.startAt(start * 1000) - this.startMs;
    if (!(end > start)) return { ...span, start: startMs / 1000 };
    const endMs = this.endAt(end * 1000) - this.startMs;
    return { ...span, start: Math.min(startMs, endMs - (end - start) * 1000) / 1000, end: endMs / 1000 };
  }

  private lateAt(place: number): number { return this.holes.filter((hole) => hole.place <= place).at(-1)?.lateMs ?? 0; }
}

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

  /** The samples of `[t0, t1)`. What the ring no longer holds is missing from the result, not padded. */
  cut(t0: number, t1: number): Float32Array {
    const parts = this.partsOf(t0, t1).map((part) => part.pcm);
    const out = new Float32Array(parts.reduce((total, part) => total + part.length, 0));
    let offset = 0;
    for (const part of parts) { out.set(part, offset); offset += part.length; }
    return out;
  }

  /** Where the samples of `cut(t0, t1)` lie in audio time. */
  clockOf(t0: number, t1: number): CutClock {
    return new CutClock(t0, this.partsOf(t0, t1).map(({ pcm, tMs }) => ({ tMs, ms: durationMs(pcm) })));
  }

  /** The stretches of sound held of `[t0, t1)`, each with its audio time. */
  private partsOf(t0: number, t1: number): { pcm: Float32Array; tMs: number }[] {
    const parts: { pcm: Float32Array; tMs: number }[] = [];
    for (const { pcm, tMs } of this.frames) {
      if (tMs + durationMs(pcm) <= t0) continue;
      if (tMs >= t1) break;
      const from = Math.max(0, samplesIn(t0 - tMs));
      const to = Math.min(pcm.length, samplesIn(t1 - tMs));
      if (to > from) parts.push({ pcm: pcm.subarray(from, to), tMs: Math.max(t0, tMs) });
    }
    return parts;
  }
}

/** Root mean square; 0 for no samples. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
