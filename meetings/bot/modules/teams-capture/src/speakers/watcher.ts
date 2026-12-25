/**
 * createTeamsSpeakers: find the participant tiles, sample them, emit a hint when one starts or
 * stops speaking.
 *
 * A hint needs three things: the tile carries Teams' voice-level outline, a speaking indicator
 * fires on it, and its display name passes the name guard. Captions are not used. When any of the
 * three is missing the watcher reports it through onObservation and sends no hint.
 */
import { createDiagnostics } from './diagnostics.js';
import { createIndicatorDetector } from './indicators.js';
import type { TeamsNameUnresolvedObservation, TeamsProducerObservation, TeamsRosterScan, TeamsSpeakerHealth } from './observations.js';
import { isSelfDisplayName } from './name-guard.js';
import { createParticipants, readMissingName } from './participants.js';
import { createScanner, participantSurfacesIn } from './scan.js';
import { teamsMeetingContainerSelectors, voiceOutlineOf } from './selectors.js';
import { createTurns } from './turns.js';

export interface TeamsSpeakersOptions {
  /** The local participant's display name; its tiles are never reported. */
  selfName?: string;
  /** A participant started (isEnd=false) or stopped (isEnd=true) speaking. tMs is wall-clock at emit. */
  onSpeaking: (name: string, id: string, isEnd: boolean, tMs: number) => void;
  /** A turn edge was withheld because the tile has no name. Carries no page text. */
  onNameUnresolved?: (observation: TeamsNameUnresolvedObservation) => void;
  /** Every diagnostic, name-unresolved included. Never turn one into a hint. */
  onObservation?: (observation: TeamsProducerObservation) => void;
  /** A participant other than the bot is in the room, speaking or not: said on every scan while they stay, and
   *  once more when their tile leaves. A record of who was there, never evidence for a voice. */
  onParticipant?: (name: string) => void;
  /** Head count of every scan (about 5 s apart), changed or not. */
  onRosterScan?: (scan: TeamsRosterScan) => void;
  log?: (msg: string) => void;
  /** How long a state change must hold before it is emitted (ms). Default 300. */
  debounceMs?: number;
  /** How often the current speaker is said again (ms). Default 2000. */
  heartbeatMs?: number;
  /** After this long with observable tiles and no speaker, `indicator-silent` is reported (ms). Default 60000. */
  indicatorSilentMs?: number;
  /** How many scans a roster name is reported for before it goes quiet. Default 3. */
  rosterEmitScans?: number;
  /** How long a one-frame change counts as speaking (ms). Default 400: longer than the gap between
   *  two voice-bar updates, short enough that the end is prompt. */
  indicatorHoldMs?: number;
  /** The clock, so windows can be tested without waiting. */
  now?: () => number;
}

export interface TeamsSpeakers {
  /** Names currently speaking. */
  getSpeaking(): string[];
  /** Coverage and liveness; callers show it, never act on it. */
  health(): TeamsSpeakerHealth;
  destroy(): void;
}

/** How often the whole page is swept again for tiles the mutation observer missed (ms). */
const RESCAN_MS = 5000;

export function createTeamsSpeakers(opts: TeamsSpeakersOptions): TeamsSpeakers {
  const log = opts.log || (() => {});
  const now = opts.now ?? (() => Date.now());
  let destroyed = false;

  const participants = createParticipants();
  const detector = createIndicatorDetector({ indicatorHoldMs: opts.indicatorHoldMs ?? 400, now });
  const diagnostics = createDiagnostics({
    onObservation: opts.onObservation,
    onNameUnresolved: opts.onNameUnresolved,
    indicatorSilentMs: opts.indicatorSilentMs ?? 60_000,
    log,
    now,
  });
  const turns = createTurns({
    selfName: opts.selfName,
    participants,
    onSpeaking: opts.onSpeaking,
    onUnresolved: diagnostics.nameUnresolved,
    onTransition: diagnostics.indicatorFired,
    debounceMs: opts.debounceMs ?? 300,
    log,
    now,
  });
  const tiles = createTileObservers({
    hasSignal: detector.hasRequiredSignal,
    withoutSignal: diagnostics.signalAbsent,
    observed(surface) {
      diagnostics.forget(surface);
      const { name, id } = participants.get(surface);
      log(`👁️ [TeamsSpeakers] Observing: ${id} (${name ? 'named' : 'no name yet'})`);
    },
    sample(surface) {
      const participant = participants.known(surface);
      if (participant) turns.sample(participant, detector.detect(surface));
    },
    released(surface) {
      const participant = participants.known(surface);
      if (!participant) return;
      // Somebody who came and went between two scans is known from their tile alone.
      readMissingName(participant);
      if (participant.name && !isSelfDisplayName(participant.name, opts.selfName)) {
        try { opts.onParticipant?.(participant.name); } catch { log('[TeamsSpeakers] participant-delivery-failed'); }
      }
      turns.forget(participant);
      participants.forget(surface);
      detector.forget(surface);
      diagnostics.forget(surface);
      log(`🗑️ [TeamsSpeakers] Removed: ${participant.id}`);
    },
  });
  const scanner = createScanner({
    selfName: opts.selfName,
    rosterEmitScans: opts.rosterEmitScans ?? 3,
    detector,
    diagnostics,
    observe: tiles.observe,
    onParticipant: opts.onParticipant,
    onRosterScan: opts.onRosterScan,
    log,
    now,
  });

  scanner.scan();

  // Tiles that appear are observed at once; tiles that leave close their turn.
  const pageObserver = new MutationObserver((mutations) => {
    if (destroyed) return;
    for (const mutation of mutations) {
      if (mutation.type !== 'childList') continue;
      mutation.addedNodes.forEach((node) => surfacesOf(node).forEach(tiles.observe));
      mutation.removedNodes.forEach((node) => surfacesOf(node).forEach(tiles.release));
    }
  });
  const container = document.querySelector(teamsMeetingContainerSelectors[0]!) || document.body;
  pageObserver.observe(container, { childList: true, subtree: true });

  const rescan = setInterval(() => { if (!destroyed) scanner.scan(); }, RESCAN_MS);
  const heartbeat = setInterval(() => {
    if (destroyed) return;
    diagnostics.checkIndicatorSilence(scanner.coverage());
    turns.reassert();
  }, opts.heartbeatMs ?? 2000);

  return {
    getSpeaking(): string[] {
      return turns.speakingIds().flatMap((id) => participants.byId(id)?.name ?? []);
    },
    health(): TeamsSpeakerHealth {
      const known = [...participants.all()];
      const named = known.filter((participant) => participant.name).length;
      const { found, observable, roster } = scanner.coverage();
      return { found, observable, named, nameUnresolved: known.length - named, transitions: diagnostics.transitions(), roster };
    },
    destroy(): void {
      destroyed = true;
      clearInterval(rescan);
      clearInterval(heartbeat);
      pageObserver.disconnect();
      tiles.clear();
      turns.clear();
      detector.clear();
      diagnostics.clear();
      participants.clear();
    },
  };
}

/** The participant surfaces in a node added to or removed from the page. */
function surfacesOf(node: Node): HTMLElement[] {
  return node.nodeType === Node.ELEMENT_NODE ? participantSurfacesIn(node as HTMLElement) : [];
}

/**
 * The observers attached to each observed tile.
 *
 * A tile is sampled when its outline's style, class or aria-hidden changes, when its subtree
 * changes, and on every animation frame while it is observed. A tile that loses its outline or
 * leaves the page is released.
 */
interface TileObservers {
  /** Start observing a surface, once. A surface without the outline is reported, not observed. */
  observe(surface: HTMLElement): void;
  /** Stop observing a surface and tell the watcher it is gone. */
  release(surface: HTMLElement): void;
  clear(): void;
}

function createTileObservers(on: {
  hasSignal: (surface: HTMLElement) => boolean;
  withoutSignal: (surface: HTMLElement) => void;
  /** Observing begins; samples follow. */
  observed: (surface: HTMLElement) => void;
  sample: (surface: HTMLElement) => void;
  released: (surface: HTMLElement) => void;
}): TileObservers {
  const attached = new Map<HTMLElement, { observers: MutationObserver[]; frame?: number }>();

  function detach(surface: HTMLElement): void {
    const tile = attached.get(surface);
    if (!tile) return;
    tile.observers.forEach((observer) => observer.disconnect());
    if (tile.frame !== undefined) cancelAnimationFrame(tile.frame);
    attached.delete(surface);
  }

  function release(surface: HTMLElement): void {
    if (!attached.has(surface)) return;
    detach(surface);
    delete surface.dataset.vexaObserverAttached;
    on.released(surface);
  }

  function sample(surface: HTMLElement): void {
    if (!attached.has(surface)) return;
    if (surface.isConnected) on.sample(surface);
    else release(surface);
  }

  /** Sample on this frame and every next one, until the surface is released. */
  function sampleEachFrame(surface: HTMLElement): void {
    const tile = attached.get(surface);
    if (tile) tile.frame = requestAnimationFrame(() => { sample(surface); sampleEachFrame(surface); });
  }

  return {
    observe(surface) {
      if (surface.dataset.vexaObserverAttached) return;
      const outline = voiceOutlineOf(surface);
      if (!outline) { on.withoutSignal(surface); return; }
      surface.dataset.vexaObserverAttached = 'true';
      on.observed(surface);

      const outlineObserver = new MutationObserver(() => sample(surface));
      outlineObserver.observe(outline, { attributes: true, attributeFilter: ['style', 'class', 'aria-hidden'] });
      const subtreeObserver = new MutationObserver(() => {
        if (on.hasSignal(surface)) sample(surface);
        else release(surface);
      });
      subtreeObserver.observe(surface, { childList: true, subtree: true });
      attached.set(surface, { observers: [outlineObserver, subtreeObserver] });

      sampleEachFrame(surface);
      sample(surface);
    },
    release,
    clear() {
      for (const surface of [...attached.keys()]) detach(surface);
    },
  };
}
