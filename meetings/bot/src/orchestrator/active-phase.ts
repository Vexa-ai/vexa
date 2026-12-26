/**
 * The active phase: the bot is in the meeting. Start the engine, then wait for the one thing that ends the
 * meeting.
 *
 * | What ends it | completion_reason |
 * |---|---|
 * | a `leave` act, a termination signal, a stop word in the chat | `stopped` |
 * | the bot was removed | `evicted` |
 * | nobody is left, or the meeting page died | `left_alone` |
 * | the time cap | `max_bot_time_exceeded` |
 */
import type { CompletionReason } from '../config/index.js';
import type { LifecycleReporter } from './lifecycle-reporter.js';
import type { Deferred, MeetingResult, OrchestratorDeps, RunOptions } from './run.js';

export type ActivePhaseResult =
  /** The engine failed to start: the bot has already left and reported `failed`. */
  | { failed: MeetingResult }
  | {
      failed?: undefined;
      /** Why the meeting ended. */
      reason: CompletionReason;
      /** Stops the watchers this phase started (the cap, aloneness, removal). */
      release(): void;
    };

/**
 * Arm the time cap first, so it bounds the engine start as well as the session. Start the engine raced
 * against the end, so a start that never settles still ends at the cap; a session already ended starts none. Watch for removal and aloneness only
 * once the engine runs: both observe the live session.
 *
 * An engine that fails to start does not leave a seated bot behind: the bot leaves the meeting and reports
 * `failed` at stage `active`.
 */
export async function runActivePhase(
  reporter: LifecycleReporter,
  deps: Pick<OrchestratorDeps, 'join' | 'pipeline' | 'aloneness' | 'recording'>,
  end: Deferred<CompletionReason>,
  recordingKey: string,
  opts: RunOptions,
): Promise<ActivePhaseResult> {
  const cap = opts.maxActiveMs && opts.maxActiveMs > 0
    ? setTimeout(() => end.resolve('max_bot_time_exceeded'), opts.maxActiveMs)
    : undefined;
  try { opts.onActive?.(); } catch { /* a hook must never change the session's course */ }

  let started = false;
  try {
    // A session that ended before it began (a stop heard while the admission was being reported) starts
    // nothing: no capture, no recording and no chat notice in a meeting its user said no to.
    if (!end.settled()) {
      started = await Promise.race([
        deps.pipeline.start().then(() => true),
        end.promise.then(() => false),
      ]);
    }
  } catch (e) {
    clearTimeout(cap);
    deps.recording?.close(recordingKey);
    await deps.join.leave('pipeline_start_failed').catch(() => { /* best-effort */ });
    await reporter.emit('failed', {
      failure_stage: 'active', completion_reason: 'join_failure', reason: String(e), exit_code: 1,
    });
    return { failed: { exitCode: 1, status: 'failed', completionReason: 'join_failure' } };
  }

  if (!started) console.error('[bot] orchestrator: session ended before the engine finished starting');
  const stopRemoval = started ? deps.join.onRemoval(() => end.resolve('evicted')) : undefined;
  const stopAloneness = started ? deps.aloneness.onAlone(() => end.resolve('left_alone')) : undefined;

  const reason = await end.promise;
  return {
    reason,
    release() {
      clearTimeout(cap);
      stopAloneness?.();
      stopRemoval?.();
    },
  };
}
