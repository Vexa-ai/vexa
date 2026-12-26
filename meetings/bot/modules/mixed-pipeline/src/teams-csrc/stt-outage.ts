/**
 * A failed transcription request never costs the window's audio: the request is kept and sent
 * again until it succeeds, and what is finally given up is recorded as a gap.
 *
 *   while the lane runs   retry after base, 2×base, 4×base … capped at max
 *   after dispose began   a waiting retry goes at once, then back to back (at most 200 ms apart) until the
 *                         final-pass deadline
 *   past the deadline     give the window up: report the error and record the missing range
 *   past the held bound   the audio of the requests waiting for a retry adds up past `heldAudioMaxMs`: the oldest
 *                         waiting ones are given up and recorded the same way, so an outage costs no more memory
 *   abandoned             the host waits no longer: what is still out is recorded, and nothing after it
 */
import type { TranscriptionResult } from '@vexa/transcribe-whisper';
import type { MissingRange } from '../transcriber/index.js';

const STT_RETRY_BASE_MS = 5000;
const STT_RETRY_MAX_MS = 60_000;
const FINAL_PASS_MS = 120_000;
/** Longest wait between retries once the final pass has begun. */
const FINAL_PASS_RETRY_MS = 200;
/** The most audio the requests waiting for a retry may hold together (ms). */
const HELD_AUDIO_MAX_MS = 600_000;
const SAMPLE_RATE = 16_000;

/** Why a request waiting for a retry was given up before the final pass: the held audio passed its bound. */
export class HeldAudioBound extends Error {
  readonly kind = 'held-audio-bound';
  constructor(readonly maxMs: number, readonly last: unknown) { super(`held audio passed ${maxMs / 1000}s while stt failed`); }
}

export interface SttOutageOptions {
  sttRetryBaseMs?: number;
  sttRetryMaxMs?: number;
  finalPassMs?: number;
  /** The most audio the requests waiting for a retry hold together (ms). Default 600000. */
  heldAudioMaxMs?: number;
  /** Told of every failed attempt, and of the final failure. */
  onError?: (error: unknown) => void;
}

export class SttOutagePolicy {
  private finalPassSince: number | undefined;
  /** The host waits no longer: the speech still owed is recorded. */
  abandoned = false;
  /** Ends the wait of each request that sleeps before a retry. */
  private readonly sleeping = new Set<() => void>();
  private readonly missing: MissingRange[] = [];
  /** The requests waiting for a retry, oldest first, with the samples each holds. */
  private readonly waiting: { samples: number; givenUp: boolean; wake?: () => void }[] = [];

  constructor(private readonly opts: SttOutageOptions) {}

  /** Run one request, which holds `samples` of audio, until it succeeds. Rejects past the final-pass deadline, and
   *  with HeldAudioBound when it is among the oldest of the waiting requests whose audio passed the held bound. */
  async run(request: () => Promise<TranscriptionResult>, samples = 0): Promise<TranscriptionResult> {
    let entry: { samples: number; givenUp: boolean; wake?: () => void } | undefined;
    try {
      for (let attempt = 1; ; attempt++) {
        try {
          return await request();
        } catch (error) {
          const { finalPassSince } = this;
          if (finalPassSince !== undefined && Date.now() - finalPassSince > (this.opts.finalPassMs ?? FINAL_PASS_MS)) throw error;
          this.opts.onError?.(error);
          if (!entry) {
            this.waiting.push(entry = { samples, givenUp: false });
            this.boundHeldAudio();
          }
          if (!entry.givenUp) await this.sleep(this.delayMs(attempt), entry);
          if (entry.givenUp) throw new HeldAudioBound(this.heldAudioMaxMs(), error);
        }
      }
    } finally {
      if (entry) this.waiting.splice(this.waiting.indexOf(entry), 1);
    }
  }

  /** Dispose began: every waiting retry goes now, from now on they run back to back, and the deadline counts. */
  beginFinalPass(): void {
    this.finalPassSince = Date.now();
    for (const wake of [...this.sleeping]) wake();
  }

  /** The host waits no longer: record `owed`, the speech without an answer, with `reason`. An answer that still
   *  comes is published; a later failure is not recorded again. */
  abandon(reason: string, owed: Omit<MissingRange, 'reason'>[]): void {
    if (this.abandoned) return;
    this.abandoned = true;
    this.missing.push(...owed.filter((range) => range.endMs > range.startMs).map(({ speakerName, startMs, endMs }) => ({ speakerName, startMs, endMs, reason })));
  }

  /** A window was given up. Reported, and recorded by capture time, with the refusal's kind and HTTP status,
   *  so the meeting carries a gap instead of a silent hole. */
  recordGivenUp(label: string, startMs: number, endMs: number, error: unknown): void {
    this.opts.onError?.(error);
    if (this.abandoned || endMs <= startMs) return;
    const bound = error instanceof HeldAudioBound ? error : undefined;
    const { kind = 'error', status } = ((bound ? bound.last : error) ?? {}) as { kind?: string; status?: number };
    const fault = `${kind}${status ? ` HTTP ${status}` : ''}`;
    const reason = bound
      ? `held-audio bound (${bound.maxMs / 1000}s) passed while stt refused the window (${fault})`
      : `stt refused the window past the final-pass deadline (${fault})`;
    // A turn's last request carries the audio of the one before: both given up are one gap.
    const before = this.missing.find((gap) => gap.speakerName === label && gap.startMs < endMs && startMs < gap.endMs);
    if (before) Object.assign(before, { startMs: Math.min(before.startMs, startMs), endMs: Math.max(before.endMs, endMs), reason });
    else this.missing.push({ speakerName: label, startMs, endMs, reason });
  }

  /** Every window given up so far. */
  missingRanges(): MissingRange[] { return this.missing.map((range) => ({ ...range })); }

  /** Wait `ms`, or until the final pass begins, or until `entry` is given up. */
  private sleep(ms: number, entry: { wake?: () => void }): Promise<void> {
    return new Promise((resolve) => {
      const wake = (): void => { clearTimeout(timer); this.sleeping.delete(wake); entry.wake = undefined; resolve(); };
      const timer = setTimeout(wake, ms);
      this.sleeping.add(wake);
      entry.wake = wake;
    });
  }

  private heldAudioMaxMs(): number { return this.opts.heldAudioMaxMs ?? HELD_AUDIO_MAX_MS; }

  /** While the waiting requests hold more audio than the bound, give the oldest up. */
  private boundHeldAudio(): void {
    const max = (this.heldAudioMaxMs() / 1000) * SAMPLE_RATE;
    let held = this.waiting.reduce((n, w) => n + (w.givenUp ? 0 : w.samples), 0);
    for (const oldest of this.waiting) {
      if (held <= max) return;
      if (oldest.givenUp) continue;
      oldest.givenUp = true;
      held -= oldest.samples;
      oldest.wake?.();
    }
  }

  /** The wait before attempt `attempt + 1`. */
  private delayMs(attempt: number): number {
    const base = this.opts.sttRetryBaseMs ?? STT_RETRY_BASE_MS;
    if (this.finalPassSince !== undefined) return Math.min(base, FINAL_PASS_RETRY_MS);
    return Math.min(this.opts.sttRetryMaxMs ?? STT_RETRY_MAX_MS, base * 2 ** (attempt - 1));
  }
}
