/**
 * Capture clock — the UTC time of each captured PCM buffer's first sample.
 *
 * Two clocks are available in the page, and each is wrong in its own way:
 *   - the SAMPLE clock (anchor + samples-so-far / rate) is smooth, but it only advances while the
 *     engine delivers audio. When the renderer drops audio (a stalled page, a starved audio
 *     thread), it falls behind UTC by the lost duration and never recovers;
 *   - the ARRIVAL clock (Date.now() at callback − buffer length) is UTC, but every late callback
 *     (event-loop jitter, a burst of queued buffers flushed after a stall) pushes it forward.
 *
 * Every consumer joins these stamps against UTC events (speaker hints, transport CSRC edges), so
 * the stamp follows the sample clock and is re-anchored to UTC whenever the sample clock has been
 * SUSTAINEDLY behind: the smallest arrival-derived anchor over a settle window (the late-callback
 * noise is always positive, so the minimum is the honest one) must exceed the current anchor by
 * more than `resyncMs`, over at least `settleMs` of wall time. A queued burst arrives within a few
 * milliseconds and is followed by on-time buffers, so it never satisfies the window; audio that was
 * really lost does, and the jump forward is the gap where that audio would have been.
 *
 * The anchor only ever moves forward: stamps are monotonic and frames never overlap.
 */

export interface CaptureClockOptions {
  /** PCM sample rate (Hz). */
  sampleRate: number;
  /** UTC source; injected in tests. Default Date.now. */
  now?: () => number;
  /** Re-anchor only when the sample clock is behind UTC by more than this. Default 500 ms. */
  resyncMs?: number;
  /** Wall time the deficit must persist before re-anchoring. Default 2000 ms. */
  settleMs?: number;
}

export interface CaptureStamp {
  /** UTC ms of the buffer's first sample. */
  tsMs: number;
  /** Set when this buffer re-anchored the clock: how far forward it moved (ms of missing audio). */
  resyncedMs?: number;
}

export interface CaptureClock {
  /** Stamp the next buffer of `samples` samples, delivered now. Call once per buffer, in order. */
  stamp(samples: number): CaptureStamp;
}

export function createCaptureClock(opts: CaptureClockOptions): CaptureClock {
  const sr = opts.sampleRate;
  const now = opts.now ?? Date.now;
  const resyncMs = opts.resyncMs ?? 500;
  const settleMs = opts.settleMs ?? 2000;

  let anchorMs: number | undefined;   // UTC of sample 0 on the current anchor
  let samplesMs = 0;                   // audio duration delivered so far
  const window: Array<{ wallMs: number; anchorEstMs: number }> = [];

  return {
    stamp(samples: number): CaptureStamp {
      const bufferMs = (samples / sr) * 1000;
      const wallMs = now();
      // The anchor this buffer's arrival implies: it ended at wallMs, began bufferMs earlier.
      const anchorEstMs = wallMs - bufferMs - samplesMs;
      if (anchorMs === undefined) anchorMs = anchorEstMs;

      window.push({ wallMs, anchorEstMs });
      while (window.length > 1 && wallMs - window[1].wallMs >= settleMs) window.shift();

      let resyncedMs: number | undefined;
      if (wallMs - window[0].wallMs >= settleMs) {
        let floor = Infinity;
        for (const w of window) if (w.anchorEstMs < floor) floor = w.anchorEstMs;
        if (floor - anchorMs > resyncMs) {
          resyncedMs = floor - anchorMs;
          anchorMs = floor;
        }
      }

      const tsMs = anchorMs + samplesMs;
      samplesMs += bufferMs;
      return resyncedMs === undefined ? { tsMs } : { tsMs, resyncedMs };
    },
  };
}
