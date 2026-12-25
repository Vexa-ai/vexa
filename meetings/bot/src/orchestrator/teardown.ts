/**
 * Leaving a meeting in order, with every step bounded: stop watching, stop the engine, close the recording,
 * leave. With no termination signal the bot stops listening and leaves first, and only then waits for the words the
 * speech service still owes. A step that fails or hangs never changes why the meeting ended.
 */
import type { CompletionReason } from '../config/index.js';
import type { OrchestratorDeps } from './run.js';

/** The longest the teardown waits for the engine to stop under a termination signal. The engine's own budget is
 *  shorter; this only cuts a stop that never settles. */
export const PIPELINE_STOP_BOUND_MS = 60_000;

/** The longest the teardown waits for an engine stopped with no termination signal. The engine waits as long as the
 *  speech service answers the words it is owed, and ends by itself once it answers nothing; this only cuts a stop that
 *  never settles. */
export const UNSIGNALLED_STOP_BOUND_MS = 600_000;

/** The longest the teardown waits for the platform leave, so a slow one cannot push the recording flush and
 *  the `completed` report past the process's stop grace. */
export const LEAVE_BOUND_MS = 8000;

/** The longest the teardown waits, after the leave, for the recording's chunks to reach storage. meeting-api keeps
 *  a stopping meeting open 45 s past the bot's last upload, and at most 125 s past the stop; when it then removes
 *  the bot, its termination signal sets the deadline that cuts this wait short of the report. */
export const RECORDING_DRAIN_BOUND_MS = 90_000;

/** What a teardown with a deadline keeps for the `completed` report after the leave. */
export const REPORT_RESERVE_MS = 4000;

/** How long the engine may take to stop: at most PIPELINE_STOP_BOUND_MS, and with a deadline (epoch ms) only
 *  what is left of it after the leave and the report. */
export function pipelineStopMs(endBy: number | undefined, now: number = Date.now()): number {
  if (endBy === undefined) return PIPELINE_STOP_BOUND_MS;
  return Math.max(0, Math.min(PIPELINE_STOP_BOUND_MS, endBy - now - LEAVE_BOUND_MS - REPORT_RESERVE_MS));
}

/** When the process will be ended, if it will. A termination signal sets it, also one that comes while the teardown
 *  runs. */
export interface Deadline {
  /** Epoch ms; undefined while none is set. */
  at(): number | undefined;
  /** Settles when the deadline is set or moved earlier. */
  moved(): Promise<void>;
}

export async function tearDown(
  deps: Pick<OrchestratorDeps, 'join' | 'pipeline' | 'recording'>,
  active: { reason: CompletionReason; pageDied: boolean; release(): void },
  recordingKey: string,
  deadline?: Deadline,
): Promise<void> {
  active.release();
  const endBy = deadline?.at();
  if (endBy === undefined && deps.pipeline.stopCapture) {
    // Nothing more is heard once capture stops, so the bot leaves at once; the words owed are waited for after.
    await within(deps.pipeline.stopCapture(), LEAVE_BOUND_MS, LEAVE_BOUND_MS + REPORT_RESERVE_MS, deadline);
    const stop = deps.pipeline.stop(deadline?.at() === undefined ? undefined : pipelineStopMs(deadline.at()));
    const handOff = signalToStop(deps.pipeline, deadline);
    const delivered = deps.recording?.close(recordingKey);
    if (!active.pageDied) await within(deps.join.leave(active.reason), LEAVE_BOUND_MS, REPORT_RESERVE_MS, deadline);
    await within(stop, deadline?.at() === undefined ? UNSIGNALLED_STOP_BOUND_MS : PIPELINE_STOP_BOUND_MS, REPORT_RESERVE_MS, deadline);
    handOff.done();
    if (delivered) await within(delivered, RECORDING_DRAIN_BOUND_MS, REPORT_RESERVE_MS, deadline);
    return;
  }
  // Given the budget, the engine records what it could not transcribe in time as missing before it is cut. With no
  // termination signal it waits for the words it is owed; a signal that comes meanwhile gives it its budget then.
  const stop = deps.pipeline.stop(endBy === undefined ? undefined : pipelineStopMs(endBy));
  const handOff = endBy === undefined ? signalToStop(deps.pipeline, deadline) : { done() { /* */ } };
  await within(stop, endBy === undefined ? UNSIGNALLED_STOP_BOUND_MS : PIPELINE_STOP_BOUND_MS,
    LEAVE_BOUND_MS + REPORT_RESERVE_MS, deadline);
  handOff.done();
  const delivered = deps.recording?.close(recordingKey);
  // A dead meeting page leaves nothing to press Leave on.
  if (!active.pageDied) await within(deps.join.leave(active.reason), LEAVE_BOUND_MS, REPORT_RESERVE_MS, deadline);
  // The process ends after the report: chunks still waiting on storage go before it.
  if (delivered) await within(delivered, RECORDING_DRAIN_BOUND_MS, REPORT_RESERVE_MS, deadline);
}

/** A termination signal that comes while an engine stopped without one waits gives that stop its budget. */
function signalToStop(pipeline: OrchestratorDeps['pipeline'], deadline?: Deadline): { done(): void } {
  let stopping = true;
  if (deadline && deadline.at() === undefined) {
    void deadline.moved().then(() => {
      const at = deadline.at();
      if (stopping && at !== undefined) void pipeline.stop(pipelineStopMs(at)).catch(() => { /* best-effort */ });
    });
  }
  return { done() { stopping = false; } };
}

/** Wait for `work` at most `boundMs`, and with a deadline, also one set while waiting, only until `reserveMs` before
 *  it. A rejection is swallowed: a step on the way out never changes why the meeting ended. */
export async function within(work: Promise<void>, boundMs: number, reserveMs: number, deadline?: Deadline): Promise<void> {
  const bound = Date.now() + boundMs;
  const done = work.then(() => 'done' as const, () => 'done' as const);
  for (;;) {
    const at = deadline?.at();
    const left = Math.min(bound, at === undefined ? Infinity : at - reserveMs) - Date.now();
    if (left <= 0) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const outcome = await Promise.race([
      done,
      new Promise<'time'>((r) => { timer = setTimeout(() => r('time'), left); }),
      ...(deadline ? [deadline.moved().then(() => 'moved' as const)] : []),
    ]);
    clearTimeout(timer);
    if (outcome !== 'moved') return;
  }
}
