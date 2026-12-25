/**
 * The head count the meeting page gives: whether it shows nobody but the bot, and for how long.
 */
import type { RemoteAudioActivitySnapshot } from './activity-tap.js';

/** How long a page-side roster scan stays trustworthy. Teams and Google Meet rescan every 5 s, so beyond this the scan
 *  loop is dead and the roster is UNKNOWN, not empty. */
export const DEFAULT_ROSTER_STALENESS_MS = 30_000;

/** One page-side head count. `participants` leaves out surfaces recognised as the bot's own and counts
 *  every surface that resolved no name; `selfSeen` says whether the bot's own was recognised. */
export interface RosterScan {
  participants: number;
  named: number;
  selfSeen: boolean;
  /** Surfaces of the others on which the page could show speech; absent where it does not say. */
  observable?: number;
}

/** Does this scan show nobody but the bot?
 *
 *  An emptied Teams room renders ONE surface, and it may carry no name the self filter can match: the
 *  scan then reads participants=1, named=0. That lone unnamed surface is the bot, unless the bot was
 *  recognised separately — then it is somebody else. No surface at all is a page we cannot read. */
export function isBotOnlyRoster(scan: RosterScan): boolean {
  if (scan.named > 0) return false;
  return scan.participants === (scan.selfSeen ? 0 : 1);
}

/** How long the roster has shown nobody but the bot, or `undefined` when it cannot say so now. */
export function rosterEmptyForMs(
  snapshot: RemoteAudioActivitySnapshot,
  now: number,
  stalenessMs: number = DEFAULT_ROSTER_STALENESS_MS,
): number | undefined {
  if (snapshot.rosterObservedAt === undefined || now - snapshot.rosterObservedAt > stalenessMs) return undefined;
  return snapshot.rosterEmptySince === undefined ? undefined : now - snapshot.rosterEmptySince;
}
