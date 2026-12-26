/**
 * The reports made when the watcher cannot do its job.
 *
 * Refusing to guess a name is right; refusing silently is not, because an anonymous transcript
 * and a broken watcher look the same to a reader. Each way the watcher can be blind has one
 * report here, each bounded: once per tile, or once per window.
 */
import type { TeamsSpeakingIndicator } from './indicators.js';
import type { TeamsNameUnresolvedObservation, TeamsProducerObservation } from './observations.js';
import { participantSurfaceShape } from './participants.js';

export interface DiagnosticsOptions {
  onObservation?: (observation: TeamsProducerObservation) => void;
  onNameUnresolved?: (observation: TeamsNameUnresolvedObservation) => void;
  log: (msg: string) => void;
  indicatorSilentMs: number;
  now: () => number;
}

/** What one scan counted. */
export interface Coverage {
  /** Participant surfaces found, whether or not they can be observed. */
  found: number;
  /** Those carrying the voice-level outline. */
  observable: number;
  /** Distinct roster names seen so far. */
  roster: number;
}

export interface Diagnostics {
  /** Hand one report to the caller. A consumer that throws does not stop the watcher. */
  deliver(observation: TeamsProducerObservation): void;

  /** A tile with no voice-level outline: `signal-absent`, once per tile. */
  signalAbsent(tile: HTMLElement): void;
  /** A turn edge on an unnamed tile: `name-unresolved`, one start and one end per turn. */
  nameUnresolved(edge: 'start' | 'end'): void;
  /** A tile entered the speaking state: `indicator-fired`; counts the transition. */
  indicatorFired(indicator: TeamsSpeakingIndicator, detail?: string): void;
  /** Called on each heartbeat: `indicator-silent` if tiles are observable and none spoke all window. */
  checkIndicatorSilence(coverage: Coverage): void;
  /** Called on each scan: `name-sources-absent`, once per window, if neither tiles nor roster can name anyone. */
  checkNameSources(coverage: Coverage, rosterPanelNames: number): void;
  /** Log a warning once when fewer than half the tiles found are observable. */
  checkCoverage(coverage: Coverage): void;

  /** Times any tile entered the speaking state. */
  transitions(): number;
  /** The tile may be reported as `signal-absent` again. */
  forget(tile: HTMLElement): void;
  clear(): void;
}

export function createDiagnostics(opts: DiagnosticsOptions): Diagnostics {
  const { log, now, indicatorSilentMs } = opts;
  const signalAbsentReported = new Set<HTMLElement>();
  let transitions = 0;
  let lastSpeakingAt = now();
  let nameSourcesAbsentAt = 0;
  let coverageWarned = false;

  function deliver(observation: TeamsProducerObservation): void {
    try {
      opts.onObservation?.(observation);
    } catch {
      log(`[TeamsSpeakers] observation-delivery-failed type=${observation.type}`);
    }
  }

  return {
    deliver,

    signalAbsent(tile) {
      if (signalAbsentReported.has(tile)) return;
      signalAbsentReported.add(tile);
      deliver({ type: 'signal-absent', platform: 'teams', signal: 'dom-outline', reason: 'outline-missing', tMs: now() });
      log(`[TeamsSpeakers] signal-absent reason=outline-missing signal=dom-outline ${participantSurfaceShape(tile)}`);
    },

    nameUnresolved(edge) {
      const observation: TeamsNameUnresolvedObservation = {
        type: 'name-unresolved', platform: 'teams', signal: 'dom-outline', reason: 'resolver-empty', edge, tMs: now(),
      };
      try {
        opts.onNameUnresolved?.(observation);
      } catch {
        log(`[TeamsSpeakers] name-unresolved-delivery-failed edge=${edge}`);
      }
      deliver(observation);
      log(`[TeamsSpeakers] name-unresolved reason=${observation.reason} signal=${observation.signal} edge=${edge}`);
    },

    indicatorFired(indicator, detail) {
      transitions++;
      lastSpeakingAt = now();
      deliver({
        type: 'indicator-fired', platform: 'teams', signal: 'dom-outline', indicator, tMs: now(), ...(detail && { detail }),
      });
      log(`[TeamsSpeakers] indicator-fired indicator=${indicator}${detail ? ` token=${detail}` : ''}`);
    },

    checkIndicatorSilence({ found, observable }) {
      if (observable <= 0 || now() - lastSpeakingAt < indicatorSilentMs) return;
      lastSpeakingAt = now();
      deliver({
        type: 'indicator-silent', platform: 'teams', signal: 'dom-outline', reason: 'no-speaking-transition-in-window',
        found, observable, windowMs: indicatorSilentMs, tMs: now(),
      });
      log(`⚠️ [TeamsSpeakers] WARN indicator-silent observable=${observable} found=${found} windowMs=${indicatorSilentMs}`
        + ' — no candidate indicator has fired; this producer is emitting no speaker attribution at all');
    },

    checkNameSources({ found, observable, roster }, rosterPanelNames) {
      const at = now();
      if (at - nameSourcesAbsentAt < indicatorSilentMs) return;
      // No tile at all is a page that has not rendered yet, not a failure to name.
      if (found === 0 || roster > 0 || transitions > 0) return;
      nameSourcesAbsentAt = at;
      deliver({
        type: 'name-sources-absent', platform: 'teams', tiles: found, observable, rosterPanelNames, namesKnown: roster,
        windowMs: indicatorSilentMs, tMs: at,
      });
      log(`[TeamsSpeakers] NAME-SOURCES-ABSENT tiles=${found} observable=${observable} `
        + `roster-panel=${rosterPanelNames} — no tile can hint and no surface has yielded a name`);
    },

    checkCoverage({ found, observable }) {
      if (coverageWarned || found === 0 || observable / found >= 0.5) return;
      coverageWarned = true;
      log(`⚠️ [TeamsSpeakers] WARN coverage-low found=${found} observable=${observable} `
        + `ratio=${(observable / found).toFixed(2)} — most matched tiles carry no `
        + 'voice-level outline, so they can never be observed or named');
    },

    transitions: () => transitions,
    forget(tile) { signalAbsentReported.delete(tile); },
    clear() { signalAbsentReported.clear(); },
  };
}
