/**
 * The three ways a track gets a name: it earned it from evidence, it is a later track of a person
 * already named, or it is the only track left for the only name left.
 *
 * Every function here reads state and changes none. The track namer acts on what they return.
 */
import {
  TRACK_NAME_CORROBORATIONS, TRACK_NAME_MIN_OWNER_SHARE, TRACK_NAME_MIN_SHARE, TRACK_NAME_SOLO_EPISODE_MS,
  TRACK_NAME_SUCCESSOR_AVG_EPISODE_MS, TRACK_NAME_SUCCESSOR_EPISODES, TRACK_NAME_SUCCESSOR_MIN_SHARE,
  TRACK_NAME_SUCCESSOR_MIN_SUPPORT_MS,
} from './thresholds.js';
import type { CoincidenceLedger, TrackEvidence } from './coincidence.js';
import { normalizeNameForIdentity } from './human-names.js';
import type { Roster } from './roster.js';

/** How a name was reached. 'evidence': this track was seen to be that person. 'elimination':
 *  nobody else could be, which is a weaker claim and is recorded as one. */
export type NamingSource = 'evidence' | 'elimination';

export interface EarnedName {
  lead: TrackEvidence;
  /** All of the track's own candidates, strongest first. */
  ranked: TrackEvidence[];
  /** The lead's share of the track's own evidence. */
  share: number;
}

/** The bars of `thresholds.ts`, overridable per namer. */
export interface VerdictBars {
  corroborations: number;
  soloEpisodeMs: number;
  minShare: number;
  minOwnerShare: number;
  successorMinSupportMs: number;
  successorEpisodes: number;
  successorAvgEpisodeMs: number;
  successorMinShare: number;
}

/** The bars, with this namer's overrides. */
export const verdictBars = (over: Partial<VerdictBars>): VerdictBars => ({
  corroborations: over.corroborations ?? TRACK_NAME_CORROBORATIONS,
  soloEpisodeMs: over.soloEpisodeMs ?? TRACK_NAME_SOLO_EPISODE_MS,
  minShare: over.minShare ?? TRACK_NAME_MIN_SHARE,
  minOwnerShare: over.minOwnerShare ?? TRACK_NAME_MIN_OWNER_SHARE,
  successorMinSupportMs: over.successorMinSupportMs ?? TRACK_NAME_SUCCESSOR_MIN_SUPPORT_MS,
  successorEpisodes: over.successorEpisodes ?? TRACK_NAME_SUCCESSOR_EPISODES,
  successorAvgEpisodeMs: over.successorAvgEpisodeMs ?? TRACK_NAME_SUCCESSOR_AVG_EPISODE_MS,
  successorMinShare: over.successorMinShare ?? TRACK_NAME_SUCCESSOR_MIN_SHARE,
});

/** What is already decided: which track anchors each name, and which tracks are named. */
export interface Standing {
  /** The first track that earned this name. A later successor never replaces it. */
  ownerOf(name: string): string | undefined;
  /** trackId → the name it carries. */
  named: ReadonlyMap<string, { name: string }>;
  /** Tracks heard and not named, in first-heard order. */
  unnamed(): string[];
}

/**
 * The name this track's evidence supports now, or null.
 *
 * Evidence for a name another track already holds is left out of the count: the tiles lag the
 * audio by about a second, so a track always accrues some time for its neighbour's name, and that
 * bleed must not veto a name the track really holds. The winner still needs corroboration (by
 * count, or one long episode), its share of this track's evidence, and the clear majority of its
 * own name's evidence across every track.
 */
export function earnedName(
  trackId: string, ledger: CoincidenceLedger, standing: Standing, bars: VerdictBars,
): EarnedName | null {
  const own = [...ledger.evidenceFor(trackId)?.values() ?? []].filter((e) => {
    const owner = standing.ownerOf(e.name);
    return owner === undefined || owner === trackId;
  });
  const earned = leading(own);
  if (!earned) return null;
  const { lead, share } = earned;
  if (lead.episodes < bars.corroborations && lead.supportMs < bars.soloEpisodeMs) return null;
  if (share < bars.minShare) return null;
  if (lead.supportMs / ledger.supportFor((name) => name === lead.name) < bars.minOwnerShare) return null;
  return earned;
}

/** A track's candidates, strongest first, with the leader's share of them all. */
function leading(candidates: TrackEvidence[]): EarnedName | null {
  const ranked = candidates.sort((a, b) => b.supportMs - a.supportMs);
  if (ranked.length === 0) return null;
  const total = ranked.reduce((sum, e) => sum + e.supportMs, 0);
  return { lead: ranked[0], ranked, share: total > 0 ? ranked[0].supportMs / total : 0 };
}

/**
 * Is this track a later appearance of a person already named, after the source id rotated?
 *
 * Returns the latest earlier track of that person, or null. Much stricter than ordinary naming: sustained
 * evidence (total, episode count, mean episode length, share), and every earlier track of that
 * person must have ended before this one was first heard. Asked only at the end of the meeting,
 * because an old source id can come back at any time and falsify it.
 */
export function successorOf(
  trackId: string, ledger: CoincidenceLedger, standing: Standing, bars: VerdictBars,
  canonicalCase: (name: string) => string,
): { predecessor: string; evidence: EarnedName } | null {
  const evidence = leading([...ledger.evidenceFor(trackId)?.values() ?? []]);
  const epoch = ledger.epoch(trackId);
  if (!evidence || !epoch) return null;
  const { lead, share } = evidence;
  if (lead.episodes < bars.successorEpisodes || lead.supportMs < bars.successorMinSupportMs) return null;
  if (lead.supportMs / lead.episodes < bars.successorAvgEpisodeMs || share < bars.successorMinShare) return null;

  const identity = (name: string): string => normalizeNameForIdentity(canonicalCase(name));
  const samePerson = (name: string): boolean => identity(name) === identity(lead.name);
  const earlier = [...standing.named].filter(([, naming]) => samePerson(naming.name)).map(([id]) => id);
  if (earlier.length === 0) return null;

  const endedAt = (id: string): number => {
    const { active, lastEndedMs } = ledger.epoch(id) ?? { active: false, lastEndedMs: undefined };
    return active ? Infinity : lastEndedMs ?? Infinity;
  };
  if (earlier.some((id) => endedAt(id) >= epoch.firstSeenMs)) return null;

  // A rotation splits one person's evidence across tracks, so they hold the name's majority together.
  const total = ledger.supportFor(samePerson);
  if (total <= 0 || ledger.supportFor(samePerson, new Set([...earlier, trackId])) / total < bars.minOwnerShare) return null;
  return { predecessor: earlier.sort((a, b) => endedAt(b) - endedAt(a))[0], evidence };
}

/**
 * Elimination: when exactly one track is unnamed and exactly one roster name is unclaimed, they
 * are each other.
 *
 * Deliberately the strictest form of the argument, because a loose one prints a person's name by
 * coin toss. Nothing fires with two unnamed tracks, with two unclaimed names, or over a roster
 * that is polluted, incomplete, under-sighted or unsettled. A track that already has a name is
 * never touched. Silence in a three-and-three meeting is the correct answer.
 */
export function lastPairing(
  roster: Roster, standing: Standing, atMs: number, tracksHeard: number,
): { trackId: string; name: string } | null {
  if (!roster.complete(atMs, tracksHeard)) return null;
  const tracks = standing.unnamed();
  const names = roster.names().filter((name) => standing.ownerOf(name) === undefined);
  return tracks.length === 1 && names.length === 1 ? { trackId: tracks[0], name: names[0] } : null;
}
