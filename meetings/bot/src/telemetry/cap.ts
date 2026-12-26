/**
 * The size ceiling on one session's tape.
 *
 * Recording is on by default and writes to the container's own disk, so one very long meeting
 * could fill it, and a bot that dies of a full disk loses the meeting. Reaching the cap stops the
 * tape and nothing else.
 */
import { signalEvent } from './events.js';

/** 250 MiB: about 50 minutes of one sound stream, less with several. */
export const DEFAULT_MAX_TAPE_BYTES = 250 * 1024 * 1024;

/** One budget shared by the tape and its sidecars. */
export interface TapeCap {
  /** Count one line against the budget. False once a line would pass the cap, and ever after. */
  admit(line: string): boolean;
  bytes(): number;
  isCapped(): boolean;
  /** So many bytes were sent and deleted: the budget is for what lies on the disk. */
  release(bytes: number): void;
}

/**
 * `onCapped` fires once, when the first line is refused: one log line, not one per dropped frame.
 * `alreadyWritten` counts the header, which is written before the budget exists.
 */
export function createTapeCap(maxBytes: number, onCapped: (bytes: number) => void, alreadyWritten = 0): TapeCap {
  let written = alreadyWritten;
  let capped = false;
  return {
    admit(line: string): boolean {
      if (capped) return false;
      // Bytes as they land on disk, not UTF-16 units: the uploader compares the file size to this cap, so
      // a tape counted short (non-ASCII names, captions) would end over it and be skipped whole.
      const bytes = Buffer.byteLength(line);
      if (written + bytes > maxBytes) {
        capped = true;
        onCapped(written);
        return false;
      }
      written += bytes;
      return true;
    },
    bytes: () => written,
    isCapped: () => capped,
    release(bytes) { written = Math.max(0, written - bytes); },
  };
}

/**
 * Read `VEXA_CAPTURE_SIGNAL_MAX_BYTES`. Unset, empty, not a number or not positive all mean the
 * default: a garbled cap is not an instruction to record without bound. A bad value is reported.
 */
export function resolveMaxTapeBytes(
  raw: string | undefined = process.env.VEXA_CAPTURE_SIGNAL_MAX_BYTES,
): number {
  if (raw === undefined || raw.trim() === '') return DEFAULT_MAX_TAPE_BYTES;
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0) {
    signalEvent('cap-invalid', { raw, using: DEFAULT_MAX_TAPE_BYTES });
    return DEFAULT_MAX_TAPE_BYTES;
  }
  return n;
}
