/**
 * A failed transcription request never costs the window's audio: the request is kept and sent
 * again until it succeeds, and what is finally given up is recorded as a gap.
 *
 *   while the lane runs   retry after base, 2×base, 4×base … capped at max
 *   after dispose began   a waiting retry goes at once, then back to back (at most 200 ms apart) until the
 *                         final-pass deadline
 *   past the deadline     give the window up: report the error and record the missing range
 *   abandoned             the host waits no longer: what is still out is recorded, and nothing after it
 */
import type { TranscriptionResult } from '@vexa/transcribe-whisper';
import type { MissingRange } from '../transcriber/index.js';

const STT_RETRY_BASE_MS = 5000;
const STT_RETRY_MAX_MS = 60_000;
const FINAL_PASS_MS = 120_000;
/** Longest wait between retries once the final pass has begun. */
const FINAL_PASS_RETRY_MS = 200;

export interface SttOutageOptions {
  sttRetryBaseMs?: number;
  sttRetryMaxMs?: number;
  finalPassMs?: number;
  /** Told of every failed attempt, and of the final failure. */
  onError?: (error: unknown) => void;
}

export class SttOutagePolicy {
  private finalPassSince: number | undefined;
  private abandoned = false;
  /** Ends the wait of each request that sleeps before a retry. */
  private readonly sleeping = new Set<() => void>();
  private readonly missing: MissingRange[] = [];

  constructor(private readonly opts: SttOutageOptions) {}

  /** Run one request until it succeeds. Rejects only past the final-pass deadline. */
  async run(request: () => Promise<TranscriptionResult>): Promise<TranscriptionResult> {
    for (let attempt = 1; ; attempt++) {
      try {
        return await request();
      } catch (error) {
        const { finalPassSince } = this;
        if (finalPassSince !== undefined && Date.now() - finalPassSince > (this.opts.finalPassMs ?? FINAL_PASS_MS)) throw error;
        this.opts.onError?.(error);
        await this.sleep(this.delayMs(attempt));
      }
    }
  }

  /** Dispose began: every waiting retry goes now, from now on they run back to back, and the deadline counts. */
  beginFinalPass(): void {
    this.finalPassSince = Date.now();
    for (const wake of [...this.sleeping]) wake();
  }

  /** The host waits no longer: record `owed`, the windows without an answer, with `reason`. An answer that still
   *  comes is published; a later failure is not recorded again. */
  abandon(reason: string, owed: Omit<MissingRange, 'reason'>[]): void {
    if (this.abandoned) return;
    this.abandoned = true;
    this.missing.push(...owed.filter((range) => range.endMs > range.startMs).map((range) => ({ ...range, reason })));
  }

  /** A window was given up. Reported, and recorded by capture time, with the refusal's kind and HTTP status,
   *  so the meeting carries a gap instead of a silent hole. */
  recordGivenUp(label: string, startMs: number, endMs: number, error: unknown): void {
    this.opts.onError?.(error);
    if (this.abandoned || endMs <= startMs) return;
    const { kind = 'error', status } = (error ?? {}) as { kind?: string; status?: number };
    const reason = `stt refused the window past the final-pass deadline (${kind}${status ? ` HTTP ${status}` : ''})`;
    this.missing.push({ speakerName: label, startMs, endMs, reason });
  }

  /** Every window given up so far. */
  missingRanges(): MissingRange[] { return this.missing.map((range) => ({ ...range })); }

  /** Wait `ms`, or until the final pass begins. */
  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => {
      const wake = (): void => { clearTimeout(timer); this.sleeping.delete(wake); resolve(); };
      const timer = setTimeout(wake, ms);
      this.sleeping.add(wake);
    });
  }

  /** The wait before attempt `attempt + 1`. */
  private delayMs(attempt: number): number {
    const base = this.opts.sttRetryBaseMs ?? STT_RETRY_BASE_MS;
    if (this.finalPassSince !== undefined) return Math.min(base, FINAL_PASS_RETRY_MS);
    return Math.min(this.opts.sttRetryMaxMs ?? STT_RETRY_MAX_MS, base * 2 ** (attempt - 1));
  }
}
