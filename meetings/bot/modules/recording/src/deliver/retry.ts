/**
 * How long an upload is tried again before its bytes are given up.
 *
 * A recording's chunks are uploaded one after another, so while one waits the next ones queue in
 * memory (about 240 KB per 15 s of audio) and land in order once the receiver is back.
 */

/**
 * A transient failure (see `isTransientUploadError`) gets at least `minAttempts` tries and is retried until
 * `budgetMs` has passed since the first try. Any other is given up at once. The budget is in time, not in tries: a
 * receiver that restarts takes tens of seconds, and a chunk given up in that window is a silent hole
 * in the recording.
 */
export interface ChunkRetryPolicy {
  /** Tries made for a transient failure before giving up, however long each one took. */
  minAttempts: number;
  /** Keep retrying a transient failure until this many ms after the first try. */
  budgetMs: number;
  /** First wait; doubles with each try. */
  baseDelayMs: number;
  /** Longest wait. */
  maxDelayMs: number;
}

export const DEFAULT_CHUNK_RETRY: ChunkRetryPolicy = {
  minAttempts: 3,
  budgetMs: 120_000,
  baseDelayMs: 500,
  maxDelayMs: 5_000,
};

/** True when another try can succeed: no HTTP answer at all (the name does not resolve, the connection
 *  is refused, reset or timed out), or a 5xx / 408 / 429. Any other 4xx is the same every time. */
export function isTransientUploadError(err: unknown): boolean {
  const status = (err as { httpStatus?: unknown } | null | undefined)?.httpStatus;
  if (typeof status !== 'number') return true;
  return status >= 500 || status === 408 || status === 429;
}

/** Run `send` until it succeeds and return how many tries it took. After each failure `delayAfter` says
 *  how long to wait, or null to give up; then the error is thrown. */
export async function withRetry(
  send: () => Promise<void>, delayAfter: (err: any, attempt: number) => number | null,
): Promise<number> {
  for (let attempt = 1; ; attempt++) {
    try {
      await send();
      return attempt;
    } catch (err) {
      const delayMs = delayAfter(err, attempt);
      if (delayMs === null) throw err;
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
  }
}
