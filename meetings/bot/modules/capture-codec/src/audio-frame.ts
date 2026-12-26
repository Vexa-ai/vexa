/**
 * An audio chunk as bytes and back.
 *
 *   no name : [Int32LE track ≥ 0]        [Float64LE ts] [Float32LE pcm…]
 *   named   : [Int32LE track | HIGH BIT] [Float64LE ts] [Int32LE nameLen] [UTF-8 name, padded to 4 bytes] [Float32LE pcm…]
 *
 * The high bit of `track` says a name follows. Real track ids never set it, so a frame written
 * before names existed decodes unchanged.
 */

const AUDIO_HEADER_BYTES = 12;     // Int32 track + Float64 ts
const NAMED_HEADER_BYTES = 16;     // + Int32 nameLen
const NAME_FLAG = 0x80000000 | 0;  // the high bit of track

/** Write one audio chunk. An empty or missing name gives the frame without a name. */
export function encodeAudioFrame(speakerIndex: number, ts: number, pcm: Float32Array, speakerName?: string): ArrayBuffer {
  const name = speakerName && speakerName.length ? speakerName : '';
  if (!name) {
    const buf = new ArrayBuffer(AUDIO_HEADER_BYTES + pcm.length * 4);
    const view = new DataView(buf);
    view.setInt32(0, speakerIndex, true);
    view.setFloat64(4, ts, true);
    new Float32Array(buf, AUDIO_HEADER_BYTES).set(pcm);
    return buf;
  }
  const nameBytes = new TextEncoder().encode(name);
  const padded = (nameBytes.length + 3) & ~3;   // keep the PCM 4-byte aligned
  const buf = new ArrayBuffer(NAMED_HEADER_BYTES + padded + pcm.length * 4);
  const view = new DataView(buf);
  view.setInt32(0, speakerIndex | NAME_FLAG, true);
  view.setFloat64(4, ts, true);
  view.setInt32(12, nameBytes.length, true);
  new Uint8Array(buf, NAMED_HEADER_BYTES, nameBytes.length).set(nameBytes);
  new Float32Array(buf, NAMED_HEADER_BYTES + padded).set(pcm);
  return buf;
}

/**
 * Read one audio frame, or null when it is too short or malformed. `ts` is returned as written.
 * `speakerName` is present only for a named frame.
 */
export function decodeAudioFrame(buf: ArrayBufferLike, byteOffset = 0, byteLength?: number):
    { speakerIndex: number; ts: number; samples: Float32Array; speakerName?: string } | null {
  const len = byteLength ?? (buf as ArrayBuffer).byteLength - byteOffset;
  if (len < AUDIO_HEADER_BYTES) return null;
  const view = new DataView(buf as ArrayBuffer, byteOffset, len);
  const raw = view.getInt32(0, true);
  const ts = view.getFloat64(4, true);
  if ((raw & NAME_FLAG) === 0) return { speakerIndex: raw, ts, samples: readPcm(view, AUDIO_HEADER_BYTES) };

  if (len < NAMED_HEADER_BYTES) return null;
  const speakerIndex = raw & 0x7fffffff;
  const nameLen = view.getInt32(12, true);
  if (nameLen < 0) return null;
  const padded = (nameLen + 3) & ~3;
  const pcmStart = NAMED_HEADER_BYTES + padded;
  if (len < pcmStart) return null;
  const speakerName = new TextDecoder().decode(new Uint8Array(buf as ArrayBuffer, byteOffset + NAMED_HEADER_BYTES, nameLen));
  return { speakerIndex, ts, samples: readPcm(view, pcmStart), speakerName };
}

/** The samples from `start` to the end, read one by one: a frame need not lie aligned in its buffer. */
function readPcm(view: DataView, start: number): Float32Array {
  const samples = new Float32Array((view.byteLength - start) >> 2);
  for (let i = 0; i < samples.length; i++) samples[i] = view.getFloat32(start + i * 4, true);
  return samples;
}
