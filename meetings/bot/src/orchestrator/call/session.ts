/**
 * A call as the orchestrator sees it: a join that is admitted at once, an engine that also joins
 * and leaves the room, and the call's own time cap.
 */
import type { Invocation } from '../../config/index.js';
import type { JoinDriver, Pipeline } from '../ports.js';
import type { CallSource } from './source.js';
import { bounded, stopSourceThenEngine } from '../bounded.js';
import { LEAVE_BOUND_MS } from '../teardown.js';

/** Nobody admits the listener: the call is active the moment the room is joined (the pipeline's
 *  start does the joining). */
export function createCallJoinDriver(): JoinDriver {
  return {
    async join() { return 'admitted'; },
    onRemoval() { return () => { /* the room's end arrives through the source */ }; },
    async leave() { /* the pipeline's capture stop leaves the room */ },
    leftWithCapture: true,
    async withdraw() { /* nothing to withdraw */ },
  };
}

/** The orchestrator's Pipeline over a call: the lane first, then the room; on stop the room is left
 *  before the lane flushes its last turn. Leaving the room is the capture's stop, and it happens once. */
export function createCallPipeline(deps: { source: Pick<CallSource, 'start' | 'stop'>; engine: Pipeline }): Pipeline {
  let left: Promise<void> | undefined;
  // A room whose disconnect hangs holds neither the engine's stop nor the words it owes.
  const leaveRoom = (): Promise<void> => (left ??= bounded(deps.source.stop(), LEAVE_BOUND_MS));
  return {
    async start() {
      await deps.engine.start();
      await deps.source.start();
    },
    async stop(budgetMs?: number) {
      await stopSourceThenEngine(leaveRoom, deps.engine, budgetMs);
    },
    async stopCapture() { await leaveRoom(); },
  };
}

/** The active-phase backstop: the call's cap. */
export function callMaxActiveMs(inv: Invocation): number {
  return (inv.call?.maxDurationSec ?? 4 * 3600) * 1000;
}
