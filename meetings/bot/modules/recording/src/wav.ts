/** The 44-byte header of a 16-bit PCM WAV file, and the conversion of float samples to 16-bit PCM. */

export const WAV_HEADER_BYTES = 44;
export const BYTES_PER_SAMPLE = 2;

/** The header over `dataSize` bytes. `format` is the 16-byte body of its `fmt ` chunk. */
export function wavHeaderOf(format: Buffer, dataSize: number): Buffer {
  const header = Buffer.alloc(WAV_HEADER_BYTES);
  header.write('RIFF', 0);
  header.writeUInt32LE(36 + dataSize, 4);
  header.write('WAVE', 8);
  header.write('fmt ', 12);
  header.writeUInt32LE(16, 16);
  format.copy(header, 20);
  header.write('data', 36);
  header.writeUInt32LE(dataSize, 40);
  return header;
}

/** The header for `dataSize` bytes of 16-bit PCM. */
export function wavHeader(sampleRate: number, channels: number, dataSize: number): Buffer {
  const blockAlign = channels * BYTES_PER_SAMPLE;
  const format = Buffer.alloc(16);
  format.writeUInt16LE(1, 0);                         // PCM
  format.writeUInt16LE(channels, 2);
  format.writeUInt32LE(sampleRate, 4);
  format.writeUInt32LE(sampleRate * blockAlign, 8);   // bytes per second
  format.writeUInt16LE(blockAlign, 12);
  format.writeUInt16LE(BYTES_PER_SAMPLE * 8, 14);
  return wavHeaderOf(format, dataSize);
}

/** Samples in [-1, 1] as little-endian int16; values outside are clipped. */
export function float32ToInt16PCM(samples: Float32Array): Buffer {
  const buffer = Buffer.alloc(samples.length * BYTES_PER_SAMPLE);
  samples.forEach((sample, i) => {
    const s = Math.max(-1, Math.min(1, sample));
    buffer.writeInt16LE(Math.round(s < 0 ? s * 0x8000 : s * 0x7FFF), i * BYTES_PER_SAMPLE);
  });
  return buffer;
}
