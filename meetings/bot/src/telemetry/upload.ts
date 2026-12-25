/**
 * Teardown: ship the session's files to meeting-api.
 *
 * One rule: the upload cannot change how the meeting ended. So it never throws, makes one attempt
 * per part (a retry would eat the shutdown grace period), and skips a part that is too large
 * rather than truncating it.
 */
import { stat } from 'node:fs/promises';
import type { Invocation } from '../config/index.js';
import { resolveMaxTapeBytes } from './cap.js';
import { signalEvent } from './events.js';
import { TAPE_PARTS, partPath, type TapePart } from './parts.js';
import type { CaptureSignalRecorder } from './recorder.js';
import { streamingTapeUploader, type TapeUploader } from './upload-transport.js';

export interface SignalUploadOptions {
  inv: Invocation;
  /** Replace the transport (tests inject a spy). Default: a streamed multipart POST. */
  upload?: TapeUploader;
  /** Skip a part larger than this. Default: the recorder's own cap. */
  maxBytes?: number;
  /** Bound on one upload. Must fit inside the container's stop grace period. */
  timeoutMs?: number;
  /** Aborted: the upload under way ends, and nothing more is sent. */
  stopped?: AbortSignal;
}

export interface TapeUploadSummary {
  uploaded: TapePart[];
  failed: TapePart[];
  skipped: TapePart[];
}

/** 60 s with no bytes moving ends a part's upload; a whole part gets this plus the time its size takes at the
 *  slowest link allowed for (upload-transport.ts). */
export const DEFAULT_UPLOAD_TIMEOUT_MS = 60_000;

const PARTS = Object.keys(TAPE_PARTS) as TapePart[];

/**
 * Upload a finished session's tape files. NEVER throws, NEVER returns a rejected promise.
 *
 * `recorder === null` (collection off) returns immediately and logs NOTHING — a deployment that
 * deliberately does not tape should not emit a line per meeting saying so.
 */
export async function uploadSignalTapes(
  recorder: CaptureSignalRecorder | null,
  opts: SignalUploadOptions,
): Promise<TapeUploadSummary> {
  const summary: TapeUploadSummary = { uploaded: [], failed: [], skipped: [] };
  if (!recorder) return summary;

  const { inv } = opts;
  // The recorder's own cap (VEXA_CAPTURE_SIGNAL_MAX_BYTES): a tape it was allowed to write is a tape
  // this may send.
  const maxBytes = opts.maxBytes ?? resolveMaxTapeBytes();
  const url = inv.recordingUploadUrl;
  if (!url) {
    // The local hot-loop path (VEXA_CAPTURE_SIGNAL=1, no control plane) lands here every run, so it
    // is one quiet line naming the reason rather than a failure.
    signalEvent('tape-upload-skipped', { reason: 'no recordingUploadUrl in the invocation' });
    summary.skipped.push(...PARTS);
    return summary;
  }
  const upload = opts.upload
    ?? streamingTapeUploader(inv, url, opts.timeoutMs ?? DEFAULT_UPLOAD_TIMEOUT_MS);

  for (const part of PARTS) {
    if (opts.stopped?.aborted) { summary.skipped.push(part); continue; }
    const filePath = partPath(recorder.path, part);
    try {
      const size = await fileSize(filePath);
      // Absent or empty: the stream never produced a record. Normal, not a fault.
      if (!size) {
        summary.skipped.push(part);
        continue;
      }
      if (size > maxBytes) {
        // Skipped, not truncated: to a replay, half a tape reads as a complete one.
        signalEvent('tape-upload-skipped', { part, path: filePath, bytes: size, max_bytes: maxBytes,
                                             reason: 'larger than the upload size guard' });
        summary.skipped.push(part);
        continue;
      }
      await upload(part, filePath, size, opts.stopped);
      signalEvent('tape-uploaded', { part, path: filePath, bytes: size,
                                     capped: recorder.isCapped() });
      summary.uploaded.push(part);
    } catch (e) {
      // Dropped, never retried into the meeting path, never rethrown.
      signalEvent('tape-upload-failed', { part, path: filePath, error: String(e) });
      summary.failed.push(part);
    }
  }
  return summary;
}

async function fileSize(path: string): Promise<number | null> {
  try {
    const s = await stat(path);
    return s.isFile() ? s.size : null;
  } catch {
    return null;
  }
}
