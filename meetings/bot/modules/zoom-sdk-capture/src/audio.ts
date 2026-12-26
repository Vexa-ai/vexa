/**
 * The SDK's PCM (signed 16-bit mono at 32 or 48 kHz) becomes 16 kHz float samples, low-pass
 * filtered first so nothing above the new rate's range folds back into speech.
 *
 * It keeps the filter's history between blocks, so use one instance per participant and a new
 * one after a gap.
 */

const OUTPUT_RATE = 16000;
/** Filter length; its delay is 31 input samples. */
const TAPS = 63;
/** How many input samples the filter's output lags behind its input. */
export const DELAY_SAMPLES = (TAPS - 1) / 2;
/** Low-pass corner (Hz), under the 8 kHz the output can carry. */
const CUTOFF_HZ = 7200;

export class PcmDecimator {
  private readonly history = new Float64Array(TAPS);
  private readonly taps: Float64Array;
  private cursor = 0;
  private count = 0;

  /** Throws `unsupported_sample_rate` for anything but 32000 or 48000. */
  constructor(readonly sampleRate: number) {
    if (sampleRate !== 32000 && sampleRate !== 48000) throw Error('unsupported_sample_rate');
    this.taps = lowPass(CUTOFF_HZ / sampleRate);
  }

  /**
   * Take one block of 16-bit little-endian samples; return the 16 kHz samples it completes.
   * Throws `invalid_pcm` for an odd byte count.
   */
  push(bytes: Uint8Array): Float32Array {
    if (bytes.byteLength % 2) throw Error('invalid_pcm');
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const step = this.sampleRate / OUTPUT_RATE;
    const out: number[] = [];
    for (let i = 0; i < bytes.byteLength; i += 2) {
      this.history[this.cursor] = view.getInt16(i, true) / 32768;
      this.cursor = (this.cursor + 1) % TAPS;
      if (++this.count % step === 0) out.push(this.filtered());
    }
    return Float32Array.from(out);
  }

  /** The filter's output at the newest sample. */
  private filtered(): number {
    let x = 0;
    for (let j = 0; j < TAPS; j++) x += this.taps[j] * this.history[(this.cursor - 1 - j + 2 * TAPS) % TAPS];
    return x;
  }
}

/** A Hamming-windowed sinc low-pass with unit gain; `cutoff` is a fraction of the sample rate. */
function lowPass(cutoff: number): Float64Array {
  const taps = Float64Array.from({ length: TAPS }, (_, i) => {
    const x = i - DELAY_SAMPLES;
    const sinc = x === 0 ? 2 * cutoff : Math.sin(2 * Math.PI * cutoff * x) / (Math.PI * x);
    return sinc * (0.54 - 0.46 * Math.cos((2 * Math.PI * i) / (TAPS - 1)));
  });
  const sum = taps.reduce((a, b) => a + b, 0);
  return taps.map((x) => x / sum);
}
