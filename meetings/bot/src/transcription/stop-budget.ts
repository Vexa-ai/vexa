/**
 * How long a stopping bot waits for its lane. With no termination signal it waits for the words still owed while the
 * speech service has a request out, not held past the speech client's own request ceiling (nor, while the client
 * holds requests back from an overloaded service, past that ceiling and the longest hold); once nothing is on its way
 * it waits until one stop budget after the last answer. A termination signal's budget cuts the wait. Either way, audio
 * still owed at the end is recorded as missing and the stop goes on.
 */
import { DEFAULT_STT_REQUEST_TIMEOUT_MS } from '@vexa/transcribe-whisper';

/** The longest one hold of an overloaded speech service lasts (the client's longest honoured Retry-After, ms). */
const LONGEST_HOLD_MS = 120_000;
import type { SttPressure } from '@vexa/transcribe-whisper';
import type { Transcribe } from './lane.js';

/** How long a stopping bot waits for its transcription lane with nothing on its way from the speech service, and the
 *  most it gives the lane under a termination signal (ms). The control plane removes a stopping bot 45–125 s after a
 *  stop; its termination signal then cuts the wait inside the signal grace, so the terminal event still names what
 *  was not transcribed. */
export const STOP_TRANSCRIBE_BUDGET_MS = 25_000;

/** How long the stop then waits for finished segments that the transcript stream has not taken yet (ms). The
 *  bot's own Redis user ends with the terminal callback, so this is their last chance. */
export const STOP_DELIVER_BUDGET_MS = 5_000;

/** What the speech service is doing for a lane: requests out and since when, and when one was last answered. A
 *  request out longer than `heldMs` (the speech client's ceiling for one request), counted from when it was sent or
 *  from the end of the client's last hold of an overloaded service, whichever is later, is not on its way: the service
 *  holding it is taken as dead. Time the client holds requests back is never read as a slow service. */
export class SttActivity {
  private readonly sent = new Map<number, number>();
  private next = 0;
  private answeredAt = 0;
  private pressure?: SttPressure;

  constructor(private readonly heldMs = DEFAULT_STT_REQUEST_TIMEOUT_MS) {}

  /** The same call, watched; what the call carries (its client's back-pressure) goes with it. */
  watch(transcribe: Transcribe & { sttPressure?: SttPressure }): Transcribe {
    this.pressure = transcribe.sttPressure;
    const watched = async (...args: Parameters<Transcribe>) => {
      const id = this.next++;
      this.sent.set(id, Date.now());
      try {
        const result = await transcribe(...args);
        this.answeredAt = Date.now();
        return result;
      } finally {
        this.sent.delete(id);
      }
    };
    return Object.assign(watched, transcribe) as Transcribe;
  }

  /** When a request was last answered; `since` when none was after it. */
  lastAnswer(since: number): number { return Math.max(since, this.answeredAt); }

  /** A request is out and not held past `heldMs`: the words owed are on their way. */
  answering(since: number): boolean {
    void since;
    const now = Date.now();
    const holdEnd = this.pressure?.lastBackoffEndMs() ?? 0;
    // While the client holds requests back, one is on its way for one hold more; a service that keeps the client
    // holding past that is taken as dead, like one that holds a request.
    const held = this.pressure?.backingOff() ? LONGEST_HOLD_MS : 0;
    for (const at of this.sent.values()) if (now - Math.max(at, holdEnd) < this.heldMs + held) return true;
    return false;
  }
}

/**
 * A lane's stop, made once per lane. Without a budget it waits for `dispose` while `stt` shows the words owed on their
 * way, and gives up after `budgetMs` with nothing on its way; without `stt` it waits `budgetMs`. A later call with a
 * budget (a termination signal that came while the stop runs) cuts the same wait to it. Past either, `abandon` records
 * what is still owed as missing. Every call settles when the one stop does. Never throws.
 */
export function createLaneStop(
  dispose: () => Promise<void>,
  budgetMs: number,
  abandon?: (reason: string) => void,
  stt?: SttActivity,
): (signalBudgetMs?: number) => Promise<void> {
  let running: Promise<void> | undefined;
  let cutAt: number | undefined;
  let wake = (): void => { /* not waiting yet */ };
  const run = async (): Promise<void> => {
    const start = Date.now();
    const done = dispose().then(() => true, () => true);
    for (;;) {
      const now = Date.now();
      const idleSince = stt ? stt.lastAnswer(start) : start;
      const owedOnItsWay = stt !== undefined && stt.answering(start);
      const until = Math.min(cutAt ?? Infinity, owedOnItsWay ? Infinity : idleSince + budgetMs);
      if (now >= until) {
        const signalled = cutAt !== undefined && cutAt <= now;
        const reason = signalled
          ? `stt had not transcribed it when the bot was told to end (stop budget ${Math.round((cutAt! - start) / 1000)}s)`
          : `stt had not transcribed it when the meeting stopped (stop budget ${Math.round(budgetMs / 1000)}s with nothing on its way)`;
        console.error(`[bot] transcription stop budget spent with audio still owed — recording it as missing (${reason})`);
        try { abandon?.(reason); } catch { /* a report must never block the stop */ }
        return;
      }
      let timer: ReturnType<typeof setTimeout> | undefined;
      const outcome = await Promise.race([
        done,
        new Promise<false>((r) => { timer = setTimeout(() => r(false), Math.min(250, until - now)); }),
        new Promise<false>((r) => { wake = () => r(false); }),
      ]);
      clearTimeout(timer);
      if (outcome === true) return;
    }
  };
  return (signalBudgetMs?: number) => {
    if (signalBudgetMs !== undefined) {
      const at = Date.now() + Math.max(0, Math.min(budgetMs, signalBudgetMs));
      cutAt = cutAt === undefined ? at : Math.min(cutAt, at);
      wake();
    }
    running ??= run();
    return running;
  };
}

/** Wait for `dispose` at most `budgetMs`; past it, `abandon` records what is still owed as missing
 *  and the stop goes on. Never throws. */
export async function boundedDispose(
  dispose: () => Promise<void>,
  budgetMs: number,
  abandon?: (reason: string) => void,
): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timedOut = new Promise<'timeout'>((r) => { timer = setTimeout(() => r('timeout'), Math.max(0, budgetMs)); });
  const done = dispose().then(() => 'done' as const, () => 'done' as const);
  const winner = await Promise.race([done, timedOut]);
  if (timer) clearTimeout(timer);
  if (winner === 'timeout') {
    const reason = `stt had not transcribed it when the meeting stopped (stop budget ${Math.round(budgetMs / 1000)}s)`;
    console.error(`[bot] transcription stop budget spent with audio still owed — recording it as missing (${reason})`);
    try { abandon?.(reason); } catch { /* a report must never block the stop */ }
  }
}
