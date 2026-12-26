/** The 44-byte header of a WAV file. */

export const WAV_HEADER_BYTES = 44;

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
