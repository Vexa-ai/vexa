/** Turning a room's audio frame into what the transcription lane takes: mono, 16 kHz, Float32. */
import type { CallAudioFrame } from './room.js';

export const TARGET_RATE = 16_000;

/** A frame whose every sample is within this of zero is digital silence: what the room delivers
 *  for a muted participant. */
export const DIGITAL_SILENCE_PEAK = 1;

/** Such a frame is not fed to the lane, so the lane sees a gap between speech, as a page capture
 *  would show, instead of an endless run of zeros. */
export function isDigitalSilence(frame: CallAudioFrame): boolean {
  const d = frame.data;
  for (let i = 0; i < d.length; i++) if (d[i] > DIGITAL_SILENCE_PEAK || d[i] < -DIGITAL_SILENCE_PEAK) return false;
  return true;
}

/** Average the channels and resample linearly to 16 kHz. */
export function toMono16k(frame: CallAudioFrame): Float32Array {
  const ch = Math.max(1, frame.channels);
  const n = Math.floor(frame.data.length / ch);
  const mono = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let s = 0;
    for (let c = 0; c < ch; c++) s += frame.data[i * ch + c];
    mono[i] = s / ch / 32768;
  }
  if (frame.sampleRate === TARGET_RATE || n === 0) return mono;
  const outN = Math.max(1, Math.round((n * TARGET_RATE) / frame.sampleRate));
  const out = new Float32Array(outN);
  const step = n / outN;
  for (let i = 0; i < outN; i++) {
    const x = i * step;
    const i0 = Math.floor(x);
    const i1 = Math.min(n - 1, i0 + 1);
    const f = x - i0;
    out[i] = mono[i0] * (1 - f) + mono[i1] * f;
  }
  return out;
}
