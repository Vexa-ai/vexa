/**
 * Turns what the microphone gives into frames of 100 ms, each with the time it was heard, and
 * notices the time in which nothing was heard: a phone stops a page's microphone for a call, a
 * locked screen or another app, and says little or nothing about it.
 */

export const SAMPLE_RATE = 16_000;
export const FRAME_SAMPLES = 1_600;
export const FRAMES_PER_SEC = SAMPLE_RATE / FRAME_SAMPLES;

/** Sound that is more than this away from where the last one ended is after a gap. */
const GAP_MS = 1_000;
/** A microphone in a room is never exactly zero for long: this much of it is a muted one. */
const MUTED_MS = 5_000;

/** `at`: when the frame's first sample was heard, epoch ms. 16-bit, because minutes of it may wait in memory. */
export interface Frame { at: number; pcm: Int16Array }
export interface Chunk { pcm: Float32Array; rate: number; /** when its last sample was heard, epoch ms */ at: number }

/** Averages the input over each output sample, so no tone above the new range folds into it. Keeps its place between chunks. */
export function createResampler(from: number, to = SAMPLE_RATE): (input: Float32Array) => Float32Array {
  if (from === to) return (input) => input;
  const step = from / to;
  let sum = 0;
  let need = step;
  return (input) => {
    const out: number[] = [];
    for (const sample of input) {
      let left = 1;
      while (left >= need) {
        sum += sample * need;
        left -= need;
        out.push(sum / step);
        sum = 0;
        need = step;
      }
      sum += sample * left;
      need -= left;
    }
    return Float32Array.from(out);
  };
}

export function createFramer(on: {
  frame: (frame: Frame) => void;
  /** Nothing was heard between these two times, epoch ms. */
  gap: (from: number, to: number) => void;
}) {
  let resampler: { rate: number; run: (input: Float32Array) => Float32Array } | null = null;
  const pending = new Int16Array(FRAME_SAMPLES);
  let filled = 0;
  /** When the next sample is expected to have been heard; null before the first. */
  let next: number | null = null;
  let zeroSince: number | null = null;

  const emit = () => {
    if (!filled || next === null) return;
    on.frame({ at: next - (filled * 1000) / SAMPLE_RATE, pcm: pending.slice() });
    pending.fill(0);
    filled = 0;
  };
  const endZeros = (now: number) => {
    if (zeroSince !== null && now - zeroSince >= MUTED_MS) on.gap(zeroSince, now);
    zeroSince = null;
  };

  return {
    push({ pcm, rate, at }: Chunk) {
      if (resampler?.rate !== rate) resampler = { rate, run: createResampler(rate) };
      const start = at - (pcm.length * 1000) / rate;
      if (next === null) next = start;
      const off = start - next;
      if (Math.abs(off) > GAP_MS) {
        if (off > 0) on.gap(next, start);
        emit();
        next = start;
      } else {
        // The sound card's clock and the phone's drift apart; follow the phone's slowly.
        next += off / 100;
      }

      if (pcm.some((sample) => sample !== 0)) endZeros(start);
      else zeroSince ??= start;

      for (const sample of resampler.run(pcm)) {
        pending[filled++] = Math.round(Math.max(-1, Math.min(1, sample)) * 32767);
        next += 1000 / SAMPLE_RATE;
        if (filled === FRAME_SAMPLES) emit();
      }
    },
    /** Whether the microphone gives only zeros, as a muted one does. */
    muted: (now: number) => zeroSince !== null && now - zeroSince >= MUTED_MS,
    /** The microphone was closed at `now`: give out what is left, and start afresh with the next sound. */
    end(now: number) {
      endZeros(now);
      if (next !== null && now - next > GAP_MS) on.gap(next, now);
      emit();
      next = null;
    },
  };
}

/** A capture.v1 audio frame: Int32 track, Float64 time heard, Float32 samples, little-endian. */
export function encodeFrame({ at, pcm }: Frame): ArrayBuffer {
  const view = new DataView(new ArrayBuffer(12 + pcm.length * 4));
  view.setInt32(0, 0, true);
  view.setFloat64(4, at, true);
  pcm.forEach((sample, i) => view.setFloat32(12 + i * 4, sample / 32767, true));
  return view.buffer as ArrayBuffer;
}

/** 0 to 1. */
export function loudness(pcm: Float32Array): number {
  let sum = 0;
  for (const sample of pcm) sum += sample * sample;
  return pcm.length ? Math.sqrt(sum / pcm.length) : 0;
}
