/**
 * The sound of a long meeting in numbered files, each small enough to be sent while the meeting goes on.
 *
 * Every file is a whole captured-signal.v1 stream: it begins with the session's header line, holds whole lines only,
 * and the frames' `seq` runs on from one to the next. A meeting that never fills one file keeps its plain name.
 */
import { appendFile, rename, rm } from 'node:fs/promises';
import { signalEvent } from './events.js';
import type { SignalWriter } from './recorder.js';

/** One full file. `name` is the part it is stored as. */
export interface SoundPart {
  name: string;
  path: string;
  /** Bytes of the file, and those of them that are its header line. */
  size: number;
  headerBytes: number;
}

/** The buffered lines reach the file in pieces of about this size, so no file can be held much below it. */
const MIN_PART_BYTES = 1024 * 1024;
/** The number is four digits of the name; a session with more files than that keeps the last one growing. */
const MAX_PARTS = 9999;

/**
 * Read `VEXA_CAPTURE_SIGNAL_PART_BYTES`: the size at which the sound goes on in a next file. Unset or empty: never, the
 * whole tape is sent at the end. Anything that is not a number of at least 1 MiB, or that the size limit of the tape does not
 * let fill up, is reported and means the same.
 */
export function resolvePartBytes(raw: string | undefined, maxTapeBytes = Infinity): number | undefined {
  if (raw === undefined || raw.trim() === '') return undefined;
  const n = Number(raw);
  if (Number.isFinite(n) && n >= MIN_PART_BYTES && n < maxTapeBytes) return n;
  signalEvent('part-size-invalid', { raw, using: 'one file, sent at the end' });
  return undefined;
}

/** Bots that were started together would fill and send their files together for the whole meeting: the first file is of a
 *  random smaller size. `path` already holds the header line. `onPart` is called with each file that is full, and at the end with the last. */
export function rollingSoundWriter({ path, header, partBytes, onPart, random = Math.random }: {
  path: string;
  header: string;
  partBytes: number;
  onPart: (part: SoundPart) => void;
  random?: () => number;
}): SignalWriter {
  const smallest = Math.min(MIN_PART_BYTES, partBytes);
  const firstBytes = smallest + random() * (partBytes - smallest);
  const headerBytes = Buffer.byteLength(header);
  let size = headerBytes;
  let parts = 0;

  const roll = async (): Promise<void> => {
    const name = `captured-signal.${String(parts + 1).padStart(4, '0')}`;
    const full = path.replace(/captured-signal\.jsonl$/, `${name}.jsonl`);
    await rename(path, full);
    parts++;
    const part: SoundPart = { name, path: full, size, headerBytes };
    size = 0;
    onPart(part);
  };

  return {
    async append(chunk) {
      const bytes = Buffer.byteLength(chunk);
      if (size > headerBytes && size + bytes > (parts ? partBytes : firstBytes) && parts < MAX_PARTS) {
        try { await roll(); } catch (e) {
          // The file just goes on growing, and is tried again with the next lines.
          signalEvent('part-roll-failed', { path, error: String(e) });
        }
      }
      const text = size === 0 ? header + chunk : chunk;
      await appendFile(path, text, 'utf8');
      size += Buffer.byteLength(text);
    },
    async end() {
      if (parts === 0) return;
      if (size > headerBytes) await roll();
      else await rm(path, { force: true });
    },
  };
}
