/**
 * The audio as an upload body: FLAC, or WAV for a service that cannot read FLAC. Both carry the same 16-bit mono
 * samples; FLAC is about half the bytes for speech.
 */

import { encodeFlac } from './flac.js';

export type AudioFormat = 'flac' | 'wav';

/** Encode Float32 samples in [-1, 1]. */
export function encodeAudio(audio: Float32Array, format: AudioFormat, sampleRate: number): Buffer {
  return format === 'flac' ? Buffer.from(encodeFlac(audio, sampleRate)) : wav(audio, sampleRate);
}

const HEADER_BYTES = 44;

function wav(samples: Float32Array, sampleRate: number): Buffer {
  const dataBytes = samples.length * 2;
  const file = Buffer.alloc(HEADER_BYTES + dataBytes);
  file.write('RIFF', 0);
  file.writeUInt32LE(36 + dataBytes, 4);
  file.write('WAVE', 8);
  file.write('fmt ', 12);
  file.writeUInt32LE(16, 16);               // size of this block
  file.writeUInt16LE(1, 20);                // PCM
  file.writeUInt16LE(1, 22);                // mono
  file.writeUInt32LE(sampleRate, 24);
  file.writeUInt32LE(sampleRate * 2, 28);   // bytes per second
  file.writeUInt16LE(2, 32);                // bytes per sample
  file.writeUInt16LE(16, 34);               // bits per sample
  file.write('data', 36);
  file.writeUInt32LE(dataBytes, 40);
  for (let i = 0; i < samples.length; i++) {
    const sample = Math.max(-1, Math.min(1, samples[i]));
    file.writeInt16LE(Math.round(sample < 0 ? sample * 0x8000 : sample * 0x7FFF), HEADER_BYTES + i * 2);
  }
  return file;
}
