/**
 * A Teams live caption: the record is stored, and its author is naming evidence. Its text is never the transcript.
 */
import type { TelemetrySink } from '../orchestrator/ports.js';
import { HINT_MAX_SKEW_MS } from './speaker-hints.js';

/** One Teams live-caption entry as it crosses the capture bridge — the caption lane's
 *  captured-signal record. Teams' OWN ASR attributes each caption to a named participant, so this
 *  is an ALTERNATIVE speaker-attribution SOURCE to the voice-level-outline hints; in THIS
 *  iteration it is observation data only. It is deliberately NOT a `HintEvent`: a hint feeds the
 *  name binder, and a caption that silently became one would change attribution behaviour under
 *  cover of a diagnostic. `t` shares the audio frames' epoch-ms clock. */
export interface TeamsCaptionRecord {
  type: 'caption';
  t: number;
  platform: 'teams';
  name: string;
  text: string;
  /** false ⇒ flushed mid-refinement at teardown (the meeting's tail), not settled. */
  stable: boolean;
  lane: 'mixed';
}

/** A telemetry sink that can ALSO store caption records. Structural and OPTIONAL: the recorder in
 *  telemetry/recorder.ts does not implement `captureCaption` yet (that file is another session's surface
 *  today), so captions currently land on the bot's log only, and the tape write lights up the
 *  moment the recorder grows the method — with no change here. Duck-typed through a named type
 *  rather than an inline cast, so the shape the recorder must implement is written down. */
export type CaptionCapableSink = TelemetrySink & { captureCaption?: (caption: TeamsCaptionRecord) => void };

/**
 * Build the Teams caption sink — the EXACT closure the bridge exposes as `__vexaTeamsCaption`,
 * factored out like makeSpeakerHintSink / makeTelemetryTap so it is offline-provable WITHOUT a
 * Playwright page.
 *
 * CLOCK CONTRACT is the hint sink's, for the same reason: the page stamps Date.now() (epoch), and
 * a page emitting a non-epoch time would store captions against a clock nothing else shares — so
 * an implausible skew is re-stamped Node-side and warned LOUDLY rather than silently kept.
 *
 * Never throws into the capture path: a caption is a diagnostic, and a diagnostic that can break a
 * meeting is worse than no diagnostic at all.
 */
export function makeTeamsCaptionSink(
  telemetry?: CaptionCapableSink,
  log: (m: string) => void = (m) => console.log(m),
  warn: (m: string) => void = (m) => console.warn(m),
  /** The caption AUTHOR, as name evidence for a transport track. Only the name and the time cross:
   *  the caption TEXT is Teams' ASR and never becomes our transcript. */
  consumeName?: (name: string, tMs: number) => void,
): { sink: (name: string, text: string, tMs?: number, stable?: boolean) => void; count: () => number; stored: () => number } {
  let count = 0;
  let stored = 0;
  return {
    count: () => count,
    stored: () => stored,
    sink: (name: string, text: string, tMs?: number, stable?: boolean): void => {
      count++;
      let t = tMs ?? Date.now();
      const skew = Math.abs(t - Date.now());
      if (skew > HINT_MAX_SKEW_MS) {
        warn(`[bot] caption-clock-skew: caption tMs=${t} is ${Math.round(skew / 1000)}s off the epoch audio clock — page emitted a non-epoch timestamp; re-stamping`);
        t = Date.now();
      }
      const record: TeamsCaptionRecord = { type: 'caption', t, platform: 'teams', name, text, stable: stable !== false, lane: 'mixed' };
      if (typeof telemetry?.captureCaption === 'function') {
        try { telemetry.captureCaption(record); stored++; }
        catch { /* telemetry must not break capture */ }
      }
      // Only a SETTLED caption is evidence: a mid-refinement entry can still change its author.
      if (record.stable && name) { try { consumeName?.(name, t); } catch { /* never break capture */ } }
      log(`[bot] teams-caption ${record.stable ? 'stable' : 'partial'} author=${name ? 'named' : 'unnamed'} chars=${text.length}`);
    },
  };
}
