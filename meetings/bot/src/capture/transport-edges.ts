/**
 * The turn edges the transport reports: which RTP contributing source became audible or quiet, stored beside the
 * captured signal and handed to the mixed lane.
 */
import type { TelemetrySink } from '../orchestrator/ports.js';
import type { RemoteAudioActivityTap } from '../orchestrator/aloneness/monitor.js';
import { HINT_MAX_SKEW_MS } from './speaker-hints.js';

/**
 * One CSRC transition as it crosses the capture bridge — the transport sensor's captured-signal
 * record.
 *
 * The mixed lane's audio is a single server-side mix, so nothing in the waveform says who is
 * speaking; the RTP layer, however, labels that mix with the sources it mixed. A transition is a
 * turn edge OBSERVED rather than inferred: `csrc` is the transport's own per-stream-stable id for
 * a source (a number, not a name — this record names nobody) and `active` is the edge's direction.
 *
 * Like `TeamsCaptionRecord` it is deliberately NOT a `HintEvent`: a hint feeds the name binder, and
 * an observation that silently became one would change attribution behaviour under cover of a
 * diagnostic. In this iteration NOTHING reads this record. `t` shares the audio frames' epoch-ms
 * clock — the only reason a stored tape can line these edges up against the audio at all.
 */
export interface CsrcRecord {
  type: 'csrc';
  t: number;
  /** The RTP contributing-source identifier (an unsigned 32-bit number, stable per stream). */
  csrc: number;
  active: boolean;
  /** 0..1 where the UA supplies it. Carried for offline analysis; never interpreted here. */
  audioLevel?: number;
  /** The media clock of the contribution, for offline alignment against the audio. */
  rtpTimestamp?: number;
  lane: 'mixed';
}

/** A telemetry sink that can ALSO store CSRC transitions. Structural + OPTIONAL for the same
 *  reason as the caption sink below: a recorder without the method degrades to log-only rather
 *  than to a throw inside the capture path. */
export type CsrcCapableSink = TelemetrySink & { captureCsrc?: (rec: CsrcRecord) => void };

/**
 * Build the mixed-lane CSRC sink — the EXACT closure the bridge exposes as `__vexaCsrc`, factored
 * out like makeSpeakerHintSink / makeTeamsCaptionSink so it is offline-provable WITHOUT a
 * Playwright page.
 *
 * CLOCK CONTRACT is the hint sink's, for the same reason and with the same treatment: the page
 * resolves each contributing source's timestamp into epoch ms before it crosses, and a page that
 * emitted something else (a raw performance clock, a media clock) would store turn edges against a
 * clock the audio does not share — so an implausible skew is re-stamped Node-side and warned
 * LOUDLY rather than silently bound to nothing.
 *
 * Never throws into the capture path: this is a diagnostic, and a diagnostic that can break a
 * meeting is worse than no diagnostic at all.
 */
export function makeCsrcSink(
  telemetry?: CsrcCapableSink,
  warn: (m: string) => void = (m) => console.warn(m),
  /** The mixed lane's turn spine. Receives the RE-STAMPED record, so the pipeline and the stored
   *  sidecar can never disagree about when an edge happened — which is the whole basis on which a
   *  replay reproduces a live run. Optional: the gmeet lane has no server-side mix to consult. */
  consume?: (ev: { csrc: number; active: boolean; tMs: number; audioLevel?: number }) => void,
  /** Aloneness: a source that starts to sound is a remote person, whatever the captured PCM reads. */
  activity?: RemoteAudioActivityTap,
): {
  sink: (csrc: number, active: boolean, tMs?: number, audioLevel?: number, rtpTimestamp?: number) => void;
  crossed: () => number;
  stored: () => number;
} {
  let crossed = 0;
  let stored = 0;
  return {
    crossed: () => crossed,
    stored: () => stored,
    sink: (csrc: number, active: boolean, tMs?: number, audioLevel?: number, rtpTimestamp?: number): void => {
      crossed++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] csrc-clock-skew: transition tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping (csrc=${csrc})`);
        t = Date.now();
      }
      const record: CsrcRecord = {
        type: 'csrc', t, csrc, active, lane: 'mixed',
        ...(typeof audioLevel === 'number' ? { audioLevel } : {}),
        ...(typeof rtpTimestamp === 'number' ? { rtpTimestamp } : {}),
      };
      if (typeof telemetry?.captureCsrc === 'function') {
        try { telemetry.captureCsrc(record); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // The lane consumes the edge AFTER it is stored: an edge the live run acted on but the
      // fixture does not contain is an edge no replay can ever reproduce.
      try { consume?.({ csrc, active, tMs: t, ...(typeof audioLevel === 'number' ? { audioLevel } : {}) }); }
      catch { /* the spine must not break capture either */ }
      // Level 0 is a source the mixer lists and nobody can hear.
      if (active && audioLevel !== 0) activity?.observeRemoteSource?.();
    },
  };
}

/** Usable range of the window below. The floor is the sensor's poll cadence (`CSRC_POLL_MS`, not
 *  imported: this file must not pull the page-side bundle into the Node build). */
const CSRC_MIN_INACTIVE_MS = 100;
const CSRC_MAX_INACTIVE_MS = 10_000;
/**
 * How long the Teams transport sensor holds a source active after its last observed contribution.
 *
 * The sensor's own default, 400 ms, spans a packet gap. A speech pause is longer: the median measured
 * on Teams sessions is 550 ms (#1383), so at 400 ms one turn splits into several activations (1.67
 * per turn against 1.13 at 800 ms). 1600 ms starts to merge different turns.
 */
const CSRC_DEFAULT_INACTIVE_MS = 800;
export function resolveCsrcInactiveMs(raw: string | undefined, warn: (m: string) => void = () => { /* silent */ }): number {
  // Blank means "no override": compose, helm and lite pass an unset setting on as an empty string.
  if (raw === undefined || raw.trim() === '') return CSRC_DEFAULT_INACTIVE_MS;
  const n = Number(raw);
  if (!Number.isFinite(n) || n < CSRC_MIN_INACTIVE_MS || n > CSRC_MAX_INACTIVE_MS) {
    warn(`[bot] VEXA_CSRC_INACTIVE_MS=${JSON.stringify(raw)} is not a usable window (finite, ${CSRC_MIN_INACTIVE_MS}..${CSRC_MAX_INACTIVE_MS}ms) — using ${CSRC_DEFAULT_INACTIVE_MS}ms`);
    return CSRC_DEFAULT_INACTIVE_MS;
  }
  return n;
}
/** The window of this process, read once. */
export const CSRC_RESOLVED_INACTIVE_MS = resolveCsrcInactiveMs(process.env.VEXA_CSRC_INACTIVE_MS, (m) => console.warn(m));
