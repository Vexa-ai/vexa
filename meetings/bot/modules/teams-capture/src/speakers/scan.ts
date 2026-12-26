/**
 * The periodic sweep: tiles found, tiles observable, roster names, coverage.
 *
 * One scan answers two questions. "Who can be heard": each participant with a voice-level outline
 * is handed to the watcher to observe. "Who is in the room": every name read from a tile or from
 * the participants panel is reported as a roster name, with how complete that roster is.
 */
import { teamsChatListSelectors, teamsChatLooseListSelector } from '../chat/selectors.js';
import type { Coverage, Diagnostics } from './diagnostics.js';
import type { IndicatorDetector } from './indicators.js';
import type { TeamsRosterScan } from './observations.js';
import { isSelfDisplayName, isTeamsDisplayNameCandidate } from './name-guard.js';
import type { TeamsNameCandidateContext } from './name-guard.js';
import { canonicalParticipantSurface } from './participants.js';
import { readTeamsRosterPanelState } from './roster-panel.js';
import type { TeamsRosterPanelState } from './roster-panel.js';
import { matchesSelector, teamsParticipantSelectors } from './selectors.js';
import { extractTeamsSpeakerName, isSelfParticipantSurface } from './tile-name.js';

/** Where a participant may be: the tile selectors, and the menu items of a collapsed roster. */
export const PARTICIPANT_SURFACE_SELECTORS: string[] = [...teamsParticipantSelectors, '[role="menuitem"]'];

/** The chat's list. Its lines are list items with a person's name in them, and no participants. */
const CHAT_LIST = [...teamsChatListSelectors, teamsChatLooseListSelector].join(',');
const isInChat = (element: Element): boolean => !!(element as any).closest?.(CHAT_LIST);

export interface ScannerOptions {
  selfName?: string;
  /** How many scans a roster name is reported for before it goes quiet. */
  rosterEmitScans: number;
  detector: Pick<IndicatorDetector, 'hasRequiredSignal'>;
  diagnostics: Diagnostics;
  /** Called for each participant that carries the voice-level outline. */
  observe: (surface: HTMLElement) => void;
  /** Told every name of every scan, for as long as the person stays. Never evidence for a voice. */
  onParticipant?: (name: string) => void;
  /** Told the head count of every scan, changed or not. */
  onRosterScan?: (scan: TeamsRosterScan) => void;
  log: (msg: string) => void;
  now: () => number;
}

export interface Scanner {
  /**
   * Sweep the page once:
   *   1. read the participants panel, if open; its names vouch for a bare lowercase name on a tile;
   *   2. collapse every selector match onto its canonical surface, each counted once;
   *   3. skip the bot's own tile for names; read every other tile's name, or count it unresolved;
   *   4. observe a surface that has the outline, report `signal-absent` for one that has not;
   *   5. tell onParticipant each roster name, report it as an observation (bounded), `roster-coverage` when it changed, and the head count;
   *   6. let diagnostics check coverage and whether any source of names exists.
   */
  scan(): Coverage;
  /** What the last scan counted. */
  coverage(): Coverage;
}

export function createScanner(opts: ScannerOptions): Scanner {
  const { selfName, detector, diagnostics, log, now } = opts;
  /** How many scans each roster name was seen in. */
  const sightings = new Map<string, number>();
  let coverage: Coverage = { found: 0, observable: 0, roster: 0 };
  let lastRosterCoverage = '';

  function readPanel(): TeamsRosterPanelState {
    try { return readTeamsRosterPanelState(document, { selfName }); } catch { return { names: [], entries: [] }; }
  }

  function reportName(name: string, nameContext: TeamsNameCandidateContext): void {
    const trimmed = name.trim();
    if (!isRosterName(trimmed, selfName, nameContext)) return;
    try { opts.onParticipant?.(trimmed); } catch { log('[TeamsSpeakers] participant-delivery-failed'); }
    const sighting = (sightings.get(trimmed) ?? 0) + 1;
    sightings.set(trimmed, sighting);
    if (sighting > opts.rosterEmitScans) return;
    diagnostics.deliver({ type: 'roster-name', platform: 'teams', name: trimmed, scan: sighting, tMs: now() });
    log(`[TeamsSpeakers] roster-name sighting ${sighting}/${opts.rosterEmitScans}`);
  }

  /** Reported when it changes, not on every scan. */
  function reportRosterCoverage({ named, participants }: { named: number; participants: number }): void {
    const key = `${named}/${participants}`;
    if (key === lastRosterCoverage) return;
    lastRosterCoverage = key;
    diagnostics.deliver({ type: 'roster-coverage', platform: 'teams', participants, named, tMs: now() });
    log(`[TeamsSpeakers] roster-coverage named=${named} participants=${participants}`);
  }

  function deliverRosterScan(count: TeamsRosterScan): void {
    try { opts.onRosterScan?.(count); } catch { log('[TeamsSpeakers] roster-scan-delivery-failed'); }
  }

  return {
    scan() {
      const panel = readPanel();
      const nameContext: TeamsNameCandidateContext = { rosterNames: panel.names };
      const namesThisScan = new Set<string>();
      let observable = 0;
      let othersObservable = 0;
      let unresolvedSurfaces = 0;
      let selfSeen = panel.entries.some((name) => !!name && isSelfDisplayName(name, selfName));

      const surfaces = participantSurfacesIn(document);
      for (const surface of surfaces) {
        const isSelf = isSelfParticipantSurface(surface, selfName);
        if (isSelf) selfSeen = true;
        else {
          const name = extractTeamsSpeakerName(surface, { nameContext });
          if (name) namesThisScan.add(name);
          else unresolvedSurfaces++;
        }
        if (detector.hasRequiredSignal(surface)) {
          observable++;
          if (!isSelf) othersObservable++;
          opts.observe(surface);
        } else {
          diagnostics.signalAbsent(surface);
        }
      }
      for (const name of panel.names) if (!isSelfDisplayName(name, selfName)) namesThisScan.add(name);

      for (const name of namesThisScan) reportName(name, nameContext);
      const count = rosterCoverage({
        namesThisScan, unresolvedSurfaces, panelEntries: panel.entries, selfName, nameContext,
      });
      reportRosterCoverage(count);
      deliverRosterScan({ participants: count.participants, named: count.named, selfSeen, observable: othersObservable });

      const found = surfaces.length;
      coverage = { found, observable, roster: sightings.size };
      diagnostics.checkNameSources(coverage, panel.names.length);
      log(`🔍 [TeamsSpeakers] Scanned ${found} participants, observing ${observable} with signal (signal-absent ${found - observable})`);
      diagnostics.checkCoverage(coverage);
      return coverage;
    },
    coverage: () => coverage,
  };
}

/** Every canonical participant surface under `root` (root included), each once, but for what stands in the chat. */
export function participantSurfacesIn(root: ParentNode): HTMLElement[] {
  const surfaces = new Set<HTMLElement>();
  for (const selector of PARTICIPANT_SURFACE_SELECTORS) {
    if (matchesSelector(root as HTMLElement, selector) && !isInChat(root as HTMLElement)) surfaces.add(canonicalParticipantSurface(root as HTMLElement));
    root.querySelectorAll(selector).forEach((element) => {
      if (element instanceof HTMLElement && !isInChat(element)) surfaces.add(canonicalParticipantSurface(element));
    });
  }
  return [...surfaces];
}

/**
 * How complete the roster is: distinct usable names, plus tiles and panel rows that are there but
 * unnamed. The bot is in neither number.
 *
 * Named surfaces are counted by name, since Teams may render one person on several of them. An
 * unnamed surface cannot be matched to another, so each counts as one more participant.
 */
export function rosterCoverage(input: {
  namesThisScan: Set<string>;
  unresolvedSurfaces: number;
  panelEntries: Array<string | null>;
  selfName?: string;
  nameContext: TeamsNameCandidateContext;
}): { named: number; participants: number } {
  const { selfName, nameContext } = input;
  const named = [...input.namesThisScan].filter((name) => isRosterName(name, selfName, nameContext)).length;
  const others = input.panelEntries.filter((name) => !name || !isSelfDisplayName(name, selfName));
  const panelNames = new Set(others.filter((name) => name && isTeamsDisplayNameCandidate(name, nameContext)));
  return { named, participants: named + input.unresolvedSurfaces + others.length - panelNames.size };
}

/** A name fit for the roster: it passes the guard and is not the bot's own. */
function isRosterName(name: string, selfName: string | undefined, nameContext: TeamsNameCandidateContext): boolean {
  return isTeamsDisplayNameCandidate(name, nameContext) && !isSelfDisplayName(name, selfName);
}
