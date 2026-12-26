/**
 * How a source's own end reaches the orchestrator, which knows two: everybody left, and the bot was put out.
 *
 * | The source says | The meeting ends |
 * |---|---|
 * | `meeting_ended` | `left_alone` |
 * | `permission_withdrawn`, `app_stopped` | `evicted` |
 *
 * The end is kept: the orchestrator starts to listen only once the lane runs, and a source may end before that.
 */
import type { AlonenessSource, JoinDriver } from '../orchestrator/ports.js';
import type { SourceEnd } from '../sources/port.js';

export interface SourceEnding {
  end(why: SourceEnd): void;
  watchRemoval(join: JoinDriver): JoinDriver;
  watchAloneness(aloneness: AlonenessSource): AlonenessSource;
}

/** One end: told at once to whoever listens, and to whoever starts to listen later. */
function latch() {
  let done = false;
  const listeners = new Set<() => void>();
  return {
    fire() {
      if (done) return;
      done = true;
      for (const cb of listeners) cb();
    },
    on(cb: () => void): () => void {
      listeners.add(cb);
      if (done) queueMicrotask(() => { if (listeners.has(cb)) cb(); });
      return () => { listeners.delete(cb); };
    },
  };
}

export function createSourceEnding(): SourceEnding {
  const left = latch(), putOut = latch();
  return {
    end(why) { (why === 'meeting_ended' ? left : putOut).fire(); },
    watchRemoval(join) {
      return {
        join: (report) => join.join(report),
        leave: (reason) => join.leave(reason),
        withdraw: (reason) => join.withdraw(reason),
        ...(join.lastSignals ? { lastSignals: () => join.lastSignals!() } : {}),
        ...(join.screenshot ? { screenshot: () => join.screenshot!() } : {}),
        onRemoval(cb) {
          const stops = [join.onRemoval(cb), putOut.on(cb)];
          return () => { for (const stop of stops) stop(); };
        },
      };
    },
    watchAloneness(aloneness) {
      return {
        onAlone(cb) {
          const stops = [aloneness.onAlone(cb), left.on(cb)];
          return () => { for (const stop of stops) stop(); };
        },
      };
    },
  };
}
