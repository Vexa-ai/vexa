/** The rule that tells a deaf bot from an empty room. */
import type { AlonenessAdapter, AlonenessVerdict } from './verdict.js';
import { DEFAULT_ROSTER_STALENESS_MS, rosterEmptyForMs } from './roster.js';

/** How long a page-side stream-presence report stays trustworthy. Beyond it the presence signal is
 *  treated as UNKNOWN and aloneness behaves exactly as it did before the deaf guard existed — a
 *  page whose rescan loop died must not be able to hold a bot open on a stale "streams connected". */
export const DEFAULT_STREAM_PRESENCE_STALENESS_MS = 30_000;

/**
 * The deaf-leave guard (#1192): connected streams delivering NOTHING are a broken capture chain,
 * never an empty room.
 *
 * ── one predicate for two cases ──────────────────────────────────────────────────────────────────
 * Frame arrival alone cannot tell an empty room (#866) from a capture chain that died (#1192): both
 * look like "no frames". Capture reports ready as soon as it is attached, before any stream exists,
 * so an empty room reaches the silence window; what separates the two cases is whether a remote
 * stream is CURRENTLY connected and live:
 *
 *   | capture attached | streams live now | frames arriving | truth                | outcome        |
 *   |------------------|------------------|-----------------|----------------------|----------------|
 *   | no               | —                | —               | not hearing yet      | fail closed    |
 *   | yes              | 0                | none            | empty room (#866)    | -> `left_alone` |
 *   | yes              | >=1              | yes             | someone there        | silence window |
 *   | yes              | >=1              | none for a window| deaf bot (#1192)    | hold, repair,  |
 *   |                  |                  |                 |                      | then leave     |
 *   | yes              | >=1, roster empty| none for a window| empty room (#1377)  | -> `left_alone` |
 *   | yes              | unknown (gmeet)  | —               | no presence oracle   | silence window |
 *
 * The roster row exists because Teams keeps its server mix connected after the last participant left:
 * the page's silence gate drops every frame of it, so by audio alone the empty room IS a deaf bot.
 *
 * It is a VETO-ONLY adapter and returns `alone` to mean "no objection" — abstaining, not voting to
 * leave. Composed with the silence adapter (the shipped default) that reads correctly; alone in an
 * `adapters` list it would abstain from everything, which is not a configuration worth having.
 *
 * It abstains whenever the presence signal cannot carry the decision:
 *   - the lane never reports presence (gmeet captures per channel — unknown => today's behaviour);
 *   - the last report is staler than `stalenessMs` (a dead page must not hold a bot open);
 *   - no stream has been reported present recently (the room really did empty — row 2);
 *   - frames are still arriving inside the window (capture is alive; silence is the room's, and a
 *     zero-energy frame keeps counting as silence exactly as before);
 *   - a fresh roster has shown nobody but the bot for longer than its own staleness (#1377). An unknown
 *     or stale roster changes nothing.
 */
export function createDeafCaptureGuardAdapter(options: {
  stalenessMs?: number;
  rosterStalenessMs?: number;
} = {}): AlonenessAdapter {
  const rosterStalenessMs = options.rosterStalenessMs ?? DEFAULT_ROSTER_STALENESS_MS;
  const stalenessMs = options.stalenessMs ?? DEFAULT_STREAM_PRESENCE_STALENESS_MS;
  return {
    name: 'deaf-capture-guard',
    evaluate(snapshot, now, windowMs): AlonenessVerdict {
      if (!snapshot.available) return 'alone';                                   // the monitor owns unavailable
      if (snapshot.streamsObservedAt === undefined) return 'alone';              // presence unknown
      if (now - snapshot.streamsObservedAt > stalenessMs) return 'alone';        // presence stale
      if (snapshot.streamsPresentAt === undefined) return 'alone';               // never any stream (row 2)
      if (now - snapshot.streamsPresentAt > stalenessMs) return 'alone';         // streams are gone (row 2)
      // Two receiver polls plus jitter. An earlier quiet period cannot mask a later stall.
      if (snapshot.streamsConnected === 1 && snapshot.quietReceiverAt !== undefined &&
          now >= snapshot.quietReceiverAt && now - snapshot.quietReceiverAt < 5000) return 'alone';
      if (snapshot.lastRemoteFrameAt !== undefined && now - snapshot.lastRemoteFrameAt < windowMs) {
        return 'alone';                                                          // capture is delivering
      }
      const emptyForMs = rosterEmptyForMs(snapshot, now, rosterStalenessMs);
      if (emptyForMs !== undefined && emptyForMs >= rosterStalenessMs) return 'alone';   // nobody left to hear
      return 'capture-fault';
    },
  };
}

export const deafCaptureGuardAdapter: AlonenessAdapter = createDeafCaptureGuardAdapter();
