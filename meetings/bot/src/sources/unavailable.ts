/** A source that cannot be used: the meeting ends `failed` with a fixed word, and nothing joins. `invalid` says the
 *  launch itself lacks a setting, so the meeting ends as a validation error that is not tried again. */
import type { MeetingBackend, SourceSound } from './port.js';

export function unavailableSource(kind: string, code: string, outcome: 'error' | 'invalid' = 'error'): MeetingBackend & { sound: SourceSound } {
  return {
    name: kind,
    sound: 'per_person',
    join: {
      async join() { return { outcome, reason: `${kind}: ${code}` }; },
      onRemoval() { return () => { /* never joined */ }; },
      async leave() { /* never joined */ },
      async withdraw() { /* never joined */ },
    },
    channelKey: (channel) => `${kind}-${channel}`,
    async startCapture() { return async () => { /* nothing runs */ }; },
  };
}
