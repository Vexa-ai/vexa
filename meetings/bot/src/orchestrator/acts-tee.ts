/**
 * One subscription to the commands, several listeners: the orchestrator first, then each named side handler
 * (in-meeting acts, the transcription language).
 *
 * The orchestrator stays unaware of the side handlers. A handler that rejects is logged under its name and
 * never stops the others.
 */
import type { Act } from '../config/index.js';
import type { ActsSource } from './ports.js';

export function teeActs(
  source: ActsSource,
  sides: Record<string, (act: Act) => void | Promise<void>>,
): ActsSource {
  return {
    subscribe(handler) {
      return source.subscribe((act) => {
        void Promise.resolve(handler(act)).catch((e) => console.error(`[bot] acts: orchestrator handler rejected: ${String(e)}`));
        for (const [name, side] of Object.entries(sides)) {
          void Promise.resolve().then(() => side(act)).catch((e) => console.error(`[bot] acts: ${name} handler rejected: ${String(e)}`));
        }
      });
    },
  };
}
