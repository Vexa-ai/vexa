/**
 * Leaving a meeting in order, with every step bounded: stop watching, stop the engine, close the recording,
 * leave. A step that fails or hangs never changes why the meeting ended.
 */
import type { CompletionReason } from '../config/index.js';
import type { OrchestratorDeps } from './run.js';
import { bounded } from './bounded.js';

/** The longest the teardown waits for the engine to stop. The engine's own budget is shorter; this only cuts
 *  a stop that never settles. */
export const PIPELINE_STOP_BOUND_MS = 60_000;

/** The longest the teardown waits for the platform leave, so a slow one cannot push the recording flush and
 *  the `completed` report past the process's stop grace. */
export const LEAVE_BOUND_MS = 8000;

export async function tearDown(
  deps: Pick<OrchestratorDeps, 'join' | 'pipeline' | 'recording'>,
  active: { reason: CompletionReason; release(): void },
  recordingKey: string,
): Promise<void> {
  active.release();
  await bounded(deps.pipeline.stop(), PIPELINE_STOP_BOUND_MS);
  deps.recording?.close(recordingKey);
  // Only a dead meeting page ends the phase as `join_failure`: there is no page left to press Leave on.
  if (active.reason !== 'join_failure') await bounded(deps.join.leave(active.reason), LEAVE_BOUND_MS);
}
