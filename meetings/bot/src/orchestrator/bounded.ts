import type { Pipeline } from './ports.js';

/** Wait for `work` at most `ms`; a rejection is swallowed. For steps on the way out, which must never
 *  hold the bot or change why the meeting ended. */
export async function bounded(work: Promise<void>, ms: number): Promise<void> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    work.catch(() => { /* best-effort */ }),
    new Promise<void>((resolve) => { timer = setTimeout(resolve, ms); }),
  ]);
  clearTimeout(timer);
}

/**
 * Stop what feeds the engine, then the engine. With a budget, the first step gets at most half of it (the video may
 * still be sending), so the engine always has time left to record what it owes as missing; the first step goes on
 * after its half.
 */
export async function stopSourceThenEngine(source: () => Promise<void>, engine: Pipeline, budgetMs?: number): Promise<void> {
  const until = budgetMs === undefined ? undefined : Date.now() + budgetMs;
  if (budgetMs === undefined) await source().catch(() => { /* best-effort */ });
  else await bounded(source(), budgetMs / 2);
  await engine.stop(until === undefined ? undefined : Math.max(0, until - Date.now()))
    .catch(() => { /* best-effort; idempotent across double-stop */ });
}
