/**
 * Who is in the room: the participant list as the platform showed it, and whether it can be
 * trusted as complete yet.
 *
 * A roster name says nothing about who is speaking. It does two things: it gives the canonical
 * casing for a name the tiles may render differently, and it makes elimination possible. The
 * second needs a complete list, so most of this file is about knowing when the list is not.
 */
import { TRACK_NAME_ROSTER_SETTLE_MS, TRACK_NAME_ROSTER_SIGHTINGS } from './thresholds.js';
import { botFamily, unnameable, type SelfIdentity } from './human-names.js';

/** What recording one roster name did. */
export type RosterSighting =
  | { kind: 'ignored' }
  | { kind: 'polluted'; name: string; botFamily: boolean; firstTime: boolean }
  | { kind: 'sighted' };

export interface RosterOptions {
  self: SelfIdentity;
  requireCanonicalDisplayName: boolean;
  /** Scans a name must appear in before elimination may use it. */
  sightings?: number;
  /** Quiet period before the roster counts as settled. */
  settleMs?: number;
}

export class Roster {
  private readonly minSightings: number;
  private readonly settleMs: number;
  /** Display name → how many scans it was seen in. */
  private readonly seen = new Map<string, number>();
  /** Lowercased name → the roster's own form of it. */
  private readonly forms = new Map<string, string>();
  private readonly pollution = new Set<string>();
  /** How many of the polluted names are bots of ours: the capture side counts those as named. */
  private bots = 0;
  private covered: { named: number; participants: number } | null = null;
  /** When a name never shown before last appeared. */
  private changedAt = -Infinity;

  constructor(private readonly opts: RosterOptions) {
    this.minSightings = opts.sightings ?? TRACK_NAME_ROSTER_SIGHTINGS;
    this.settleMs = opts.settleMs ?? TRACK_NAME_ROSTER_SETTLE_MS;
  }

  /** The platform listed this person. A placeholder or a bot of ours is recorded as pollution
   *  rather than dropped, so the refusal to eliminate is visible instead of looking like an
   *  empty roster. */
  sight(name: string, atMs: number): RosterSighting {
    const shown = (name || '').trim();
    if (!shown) return { kind: 'ignored' };
    const { self, requireCanonicalDisplayName } = this.opts;
    const isUnnameable = unnameable(shown, self, requireCanonicalDisplayName);
    if (isUnnameable || botFamily(shown, self)) {
      const firstTime = !this.pollution.has(shown);
      this.pollution.add(shown);
      if (firstTime && !isUnnameable) this.bots++;
      return { kind: 'polluted', name: shown, botFamily: !isUnnameable, firstTime };
    }
    if (!this.seen.has(shown)) this.changedAt = atMs;
    this.seen.set(shown, (this.seen.get(shown) ?? 0) + 1);
    this.forms.set(shown.toLowerCase(), shown);
    return { kind: 'sighted' };
  }

  /** The capture side's own account: how many participants it saw and how many it could name.
   *  Bots of ours are discounted from `named`, so a room holding only another bot reads as
   *  incomplete rather than as a complete roster of one. */
  recordCoverage(named: number, participants: number): void {
    this.covered = { named: Math.max(0, named - this.bots), participants };
  }

  /** The roster's casing for a name it has seen; otherwise the name unchanged. */
  canonicalCase(name: string): string { return this.forms.get(name.toLowerCase()) ?? name; }

  /**
   * Has the roster stopped changing, and is it not provably behind?
   *
   * Quiet: no new name for `settleMs`. Not behind: it lists at least as many people as tracks
   * were heard. A roster of one while two sources are audible has not caught up, however long it
   * has been still. A meeting whose roster never reports is settled: there is nothing to wait for.
   */
  settled(atMs: number, tracksHeard: number): boolean {
    if (this.changedAt === -Infinity) return true;
    return atMs - this.changedAt >= this.settleMs && this.seen.size >= tracksHeard;
  }

  /**
   * May elimination reason over this roster? "The only name left" is an argument only when every name in the
   * list could be a person, the capture side could name everyone it saw, no name is a one-scan flicker, and
   * the list has settled.
   */
  complete(atMs: number, tracksHeard: number): boolean {
    const { covered } = this;
    return this.pollution.size === 0
      && covered !== null && covered.participants > 0
      && covered.named === covered.participants && covered.named === this.seen.size
      && [...this.seen.values()].every((n) => n >= this.minSightings)
      && this.settled(atMs, tracksHeard);
  }

  /** Every listed name, in first-sighted order. */
  names(): string[] { return [...this.seen.keys()]; }

  /** name → number of scans it was sighted in. */
  sightings(): Record<string, number> { return Object.fromEntries(this.seen); }

  /** Names recorded as pollution. */
  polluted(): string[] { return [...this.pollution]; }

  coverage(): { named: number; participants: number } | null { return this.covered; }
}
