/**
 * The stand-ins used when the browser cannot start: a join that reports the error and a pipeline that does nothing, so
 * the orchestrator still ends the meeting in a clean `failed` (join_failure).
 */
import type { JoinDriver, Pipeline } from '../orchestrator/ports.js';

export function noBrowserJoinDriver(reason: string): JoinDriver {
  return {
    async join() { console.error(`[bot] no browser session: ${reason}`); return { outcome: 'error', reason: `no browser session: ${reason}` }; },
    onRemoval() { return () => { /* */ }; },
    async leave() { /* */ },
    async withdraw() { /* no browser — nothing to withdraw */ },
  };
}

export function noBrowserPipeline(): Pipeline {
  return { async start() { /* */ }, async stop() { /* */ } };
}
