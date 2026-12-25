/**
 * Typed observations of the capture path, stored beside the captured signal.
 */
import type { TelemetrySink } from '../orchestrator/ports.js';
import { HINT_MAX_SKEW_MS } from './speaker-hints.js';

/**
 * One typed observation from the capture path, as it crosses the bridge.
 *
 * Every producer here already emits typed observations — `signal-absent`, `indicator-silent`,
 * `captions-absent`, `main-audio-absent`, `csrc-poll-error` — and until now every one of them was
 * ONLY a log line, in a pod that is deleted minutes later. So a stored fixture could reproduce
 * what the bot HEARD but never what it NOTICED, and the question a fixture is usually asked —
 * "was the signal missing, or did we mis-read a signal that was there?" — had no answer inside
 * the fixture at all. They are data now. The log lines are unchanged: this is additive.
 *
 * `observation` is the producer's own payload, carried VERBATIM. The bridge adds only arrival
 * metadata (when, from which producer, in which lane) and interprets nothing — a bridge that
 * normalized these would be deciding, at capture time, what a later analysis is allowed to see.
 */
export interface ObservationRecord {
  type: 'observation';
  /** Epoch ms — the same clock the frames, hints, captions and transitions carry. */
  t: number;
  /** Which producer emitted it: 'teams-speakers' · 'teams-captions' · 'teams-codec' · 'mixed' · 'csrc' · 'bot' · 'tape'. */
  source: string;
  lane: 'gmeet' | 'mixed';
  observation: Record<string, unknown>;
}

/** A telemetry sink that can ALSO store observations. Structural + OPTIONAL, as above. */
export type ObservationCapableSink = TelemetrySink & { captureObservation?: (rec: ObservationRecord) => void };

/**
 * Build the observation sink — the EXACT closure the bridge exposes as `__vexaObservation`,
 * factored out like its siblings so it is offline-provable WITHOUT a Playwright page.
 *
 * A payload that is not an object (a page handing over a string, or nothing at all) is wrapped
 * rather than dropped: a malformed observation still says that something happened, and dropping
 * it would make the sidecar quietly disagree with the log. Clock guard as everywhere else.
 */
export function makeObservationSink(
  lane: 'gmeet' | 'mixed',
  telemetry?: ObservationCapableSink,
  warn: (m: string) => void = (m) => console.warn(m),
  /** The ONE observation the lane consumes rather than merely stores: a roster display name.
   *  Everything else here stays a diagnostic. Called with the re-stamped time, after storage, for
   *  the same reason the transport edges are — a fixture that lacks what the run acted on cannot
   *  reproduce the run. */
  consumeRosterName?: (name: string, tMs: number) => void,
  /** …and the producer's account of how much of the roster it could read. */
  consumeRosterCoverage?: (named: number, participants: number, tMs: number) => void,
): { sink: (source: string, obs: unknown, tMs?: number) => void; crossed: () => number; stored: () => number } {
  let crossed = 0;
  let stored = 0;
  return {
    crossed: () => crossed,
    stored: () => stored,
    sink: (source: string, obs: unknown, tMs?: number): void => {
      crossed++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] observation-clock-skew: tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (source=${source})`);
        t = Date.now();
      }
      const payload: Record<string, unknown> = obs && typeof obs === 'object'
        ? obs as Record<string, unknown>
        : { note: String(obs) };
      if (typeof telemetry?.captureObservation === 'function') {
        try { telemetry.captureObservation({ type: 'observation', t, source, lane, observation: payload }); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // A roster name is WHO IS IN THE ROOM. It is not a hint and carries no time of speech, so it
      // can never attribute a turn on its own — it supplies canonical casing and it is what lets the
      // namer conclude, when one track and one name are all that remain, that they are each other.
      if (payload.type === 'roster-name' && typeof payload.name === 'string' && payload.name) {
        try { consumeRosterName?.(payload.name, t); } catch { /* never breaks capture */ }
      }
      if (payload.type === 'roster-coverage'
        && typeof payload.named === 'number' && typeof payload.participants === 'number') {
        try { consumeRosterCoverage?.(payload.named, payload.participants, t); } catch { /* never breaks capture */ }
      }
    },
  };
}
