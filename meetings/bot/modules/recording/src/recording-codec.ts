/**
 * One master media file from a recording's chunks, already in order. Buffers in, buffer out.
 *
 *   webm: the chunks joined byte for byte. Chunk 0 carries the container header and the first cluster,
 *         later chunks are clusters only, so stacking them gives a valid file. (ffmpeg's concat
 *         demuxer would drop the cluster-only chunks.)
 *   wav:  every chunk's header removed, the PCM joined, one header with the right sizes put in front;
 *         the format is the first chunk's.
 *
 * Meeting API holds the same logic in Python (recordings/recording_codec.py). Both are held to the
 * vectors in contracts/golden/, so a change here is mirrored there.
 */

import { WAV_HEADER_BYTES, wavHeaderOf } from './wav';

const WAVE_FORMAT_EXTENSIBLE = 0xfffe;
/** A real WAV holds a handful of chunks before `data`; a buffer of empty ones is refused, not walked. */
const MAX_RIFF_CHUNKS = 1000;

/** Walk the RIFF chunk list (id(4) + size(4) + body, odd bodies padded to even) for `fmt ` and
 *  `data`. A standard WAV carries chunks between them — ffmpeg writes LIST/INFO by default — so
 *  `data` is located, never assumed at offset 36. `fmtChunk` is the 16-byte PCM fmt body copied
 *  verbatim into the master. A WAVE_FORMAT_EXTENSIBLE body is cut to that prefix with the real
 *  format tag, which it keeps in its subformat, put back: 0xFFFE means nothing without the rest.
 *  The payload is the data body by its declared size, falling back to the rest of the buffer when
 *  that size is 0 or overruns — a streaming writer stamps a placeholder and appends. */
function parseWavHeader(buf: Buffer): { fmtChunk: Buffer; payload: Buffer } {
  if (buf.length < WAV_HEADER_BYTES) throw new Error("WAV chunk shorter than the 44-byte header");
  if (buf.toString("ascii", 0, 4) !== "RIFF" || buf.toString("ascii", 8, 12) !== "WAVE")
    throw new Error("WAV chunk missing RIFF/WAVE magic");

  let fmtChunk: Buffer | null = null;
  let pos = 12;
  for (let walked = 0; walked < MAX_RIFF_CHUNKS && pos + 8 <= buf.length; walked++) {
    const id = buf.toString("ascii", pos, pos + 4);
    const size = buf.readUInt32LE(pos + 4);
    const bodyAt = pos + 8;
    if (id === "fmt ") {
      if (bodyAt + 16 > buf.length) throw new Error("WAV 'fmt ' chunk runs past the end of the buffer");
      fmtChunk = buf.subarray(bodyAt, bodyAt + 16);
      if (fmtChunk.readUInt16LE(0) === WAVE_FORMAT_EXTENSIBLE && size >= 40 && bodyAt + 40 <= buf.length)
        fmtChunk = Buffer.concat([buf.subarray(bodyAt + 24, bodyAt + 26), fmtChunk.subarray(2)]);
    } else if (id === "data") {
      if (fmtChunk === null) throw new Error("WAV chunk has 'data' before any 'fmt ' chunk");
      const end = size > 0 && size <= buf.length - bodyAt ? bodyAt + size : buf.length;
      return { fmtChunk, payload: buf.subarray(bodyAt, end) };
    }
    if (size > buf.length - bodyAt) break; // a size running past the buffer — nothing further parses
    pos = bodyAt + size + (size & 1);
  }
  throw new Error(`WAV chunk has no parsable 'data' chunk${fmtChunk === null ? " and no 'fmt ' chunk" : ""}`);
}

/** Join WAV chunks under one corrected header. Empty chunks are skipped; a differing format throws. */
function buildWavMaster(chunks: Buffer[]): Buffer {
  const parsed = chunks.filter((chunk) => chunk.length >= WAV_HEADER_BYTES).map(parseWavHeader);
  if (parsed.length === 0) throw new Error("buildWavMaster requires at least one non-empty chunk");
  const { fmtChunk } = parsed[0];
  const odd = parsed.findIndex((chunk) => !chunk.fmtChunk.equals(fmtChunk));
  if (odd >= 0) throw new Error(`WAV fmt chunk mismatch at chunk index ${odd}`);
  const payloads = parsed.map((chunk) => chunk.payload);
  const dataSize = payloads.reduce((sum, payload) => sum + payload.length, 0);
  return Buffer.concat([wavHeaderOf(fmtChunk, dataSize), ...payloads]);
}

/** Join WebM chunks byte for byte. An empty final chunk adds nothing. */
function buildWebmMaster(chunks: Buffer[]): Buffer {
  if (chunks.length === 0) throw new Error("buildWebmMaster requires at least one chunk");
  return Buffer.concat(chunks);
}

/**
 * Build the master file from chunks already ordered by seq.
 * A WebM master plays correctly but carries no total duration, so seeking is approximate.
 */
export function buildRecordingMaster(format: "webm" | "wav", chunks: Buffer[]): Buffer {
  return format === "wav" ? buildWavMaster(chunks) : buildWebmMaster(chunks);
}
