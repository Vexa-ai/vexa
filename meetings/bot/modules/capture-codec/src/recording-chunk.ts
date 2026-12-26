/**
 * A piece of the meeting's recording (the combined media file) as bytes and back.
 *
 *   [Int32LE 'REC1'] [Int32LE seq] [Int32LE isFinal] [Int32LE format] [media bytes…]
 *
 * It rides the same socket as audio frames, so it opens with a magic number no audio frame can
 * start with: a receiver tries this decoder first and falls through to audio on null.
 * Only the desktop app sends recordings this way; a bot uploads them over HTTP.
 */

const REC_MAGIC = 0x52454331;     // 'REC1'
const REC_HEADER_BYTES = 16;
/** The format field is an index into this list. */
const REC_FORMATS = ['webm', 'wav'] as const;
export type RecordingFormat = typeof REC_FORMATS[number];

/** Write one chunk. The final chunk may be empty: `isFinal` alone says the recording is complete. */
export function encodeRecordingChunk(seq: number, isFinal: boolean, format: RecordingFormat, bytes: Uint8Array): ArrayBuffer {
  const buf = new ArrayBuffer(REC_HEADER_BYTES + bytes.length);
  const view = new DataView(buf);
  view.setInt32(0, REC_MAGIC, true);
  view.setInt32(4, seq, true);
  view.setInt32(8, isFinal ? 1 : 0, true);
  const code = REC_FORMATS.indexOf(format);
  view.setInt32(12, code < 0 ? 0 : code, true);
  new Uint8Array(buf, REC_HEADER_BYTES).set(bytes);
  return buf;
}

/** Read one chunk, or null when the frame does not start with the magic number. */
export function decodeRecordingChunk(buf: ArrayBufferLike, byteOffset = 0, byteLength?: number):
    { seq: number; isFinal: boolean; format: RecordingFormat; bytes: Uint8Array } | null {
  const len = byteLength ?? (buf as ArrayBuffer).byteLength - byteOffset;
  if (len < REC_HEADER_BYTES) return null;
  const view = new DataView(buf as ArrayBuffer, byteOffset, len);
  if (view.getInt32(0, true) !== REC_MAGIC) return null;
  const seq = view.getInt32(4, true);
  const isFinal = view.getInt32(8, true) === 1;
  const format = REC_FORMATS[view.getInt32(12, true)] ?? 'webm';
  const bytes = new Uint8Array(buf as ArrayBuffer, byteOffset + REC_HEADER_BYTES, len - REC_HEADER_BYTES);
  return { seq, isFinal, format, bytes };
}
