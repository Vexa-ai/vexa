/**
 * A stopping bot waits a bounded time for its lane to finish; audio still owed after that is recorded as missing and
 * the stop goes on.
 */

/** How long a stopping bot waits for its transcription lane to finish (ms). The control plane
 *  destroys a stopping bot after STOP_RECONCILE_GRACE_S (45 s by default); a bot still draining a
 *  saturated STT then never sends its terminal event, and the meeting loses the record of what was
 *  not transcribed along with it. 25 s leaves room for the leave, the
 *  recording's last chunk and the terminal callback. */
export const STOP_TRANSCRIBE_BUDGET_MS = 25_000;

/** How long the stop then waits for finished segments that the transcript stream has not taken yet (ms). The
 *  bot's own Redis user ends with the terminal callback, so this is their last chance. */
export const STOP_DELIVER_BUDGET_MS = 5_000;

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
