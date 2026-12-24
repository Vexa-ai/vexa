/**
 * ClusterNameBinder: the segmentation lane's namer. A segmentation turn has a stable but meaningless id
 * ("speaker_0"); this gives it the name the UI showed during the turn's own time window.
 *
 * Resolution, in order:
 *   1. window match   the name lit longest inside the turn, if it clears the bars below;
 *   2. cluster vote   the majority of names earlier resolved for this id (an id keeps its
 *                     identity through hint gaps);
 *   3. provisional    the id itself. When a later turn resolves it, `onLateResolve` fires and the
 *                     caller repaints what it already published.
 */
import { envNumber, HintTurns, type HintEvent, type HintKind, type LitTime } from './hint-turns.js';

export type { HintEvent, HintKind } from './hint-turns.js';

// ── the bars a window match must clear ──────────────────────────────────────────────────────────

/** ± slack added to the turn's window when looking for candidate hints. */
const DEFAULT_MATCH_TOLERANCE_MS = envNumber('VEXA_MATCH_TOLERANCE_MS', 2500);
/** Share of the turn the winning name must cover. A stale tile near the edge cannot win just for
 *  being the only hint present. */
const MIN_MATCH_COVERAGE = envNumber('VEXA_HINT_MIN_COVERAGE', 0.35);
/** Lit time inside the turn the winner needs, ms. */
const MIN_MATCH_SUPPORT_MS = envNumber('VEXA_HINT_MIN_SUPPORT_MS', 450);
/** The winner's share of all lit time in the turn. */
const MIN_MATCH_CONFIDENCE = envNumber('VEXA_HINT_MIN_CONFIDENCE', 0.6);
/** How far outside the turn lit time still counts as support, ms. */
const HINT_SUPPORT_SLACK_MS = envNumber('VEXA_HINT_SUPPORT_SLACK_MS', 500);
/** Two candidates within this much lit time are a tie, and the more recently lit wins: the
 *  previous speaker's lingering tile must not outvote the current speaker's fresh one. */
const RECENCY_TIE_MS = 1000;
/** Two people lit through the whole turn split the lit time evenly, which would put the winner under
 *  `MIN_MATCH_CONFIDENCE`. That one case may skip it: exactly two names, each lit for this share of the turn
 *  itself, their lit times within the spread. A handover is not such a tie: the turn belongs to the first
 *  speaker, and naming the second would put words under the wrong name. */
const TRUE_TIE_MIN_LIT = 0.9;
const TRUE_TIE_SPREAD = 0.1;
/** Votes a challenger needs over an id's current name to flip it. */
const NAME_SWITCH_MARGIN = envNumber('VEXA_NAME_SWITCH_MARGIN', 2);

export interface CommitInfo {
  /** The segmentation's provisional id, stable for the session. */
  clusterId: string;
  /** Audio-time start and end of the turn, wall-clock ms. */
  tStartMs: number;
  tEndMs: number;
}

export interface ResolvedAttribution {
  /** A display name, or the cluster id itself (provisional). */
  speakerName: string;
  source: 'window-match' | 'cluster-vote' | 'provisional-cluster-id';
  /** Near 1 for an unambiguous window match; lower for a vote majority; 0 when provisional. */
  confidence: number;
}

export interface ClusterNameBinderConfig {
  /** Override per-kind lag (ms). Merged over the defaults. */
  kindLagMs?: Partial<Record<HintKind, number>>;
  matchToleranceMs?: number;
  /** Max hint turns retained per kind. */
  hintLogLimit?: number;
  /** An id's accepted name changed. The caller repaints that id's pending and published rows. */
  onLateResolve?: (clusterId: string, resolvedName: string) => void;
}

export interface ResolveOptions {
  /** Count a window match as a vote for the id. Default true. */
  recordVote?: boolean;
}

export class ClusterNameBinder {
  /** Settable after construction: the host wires it once both exist. */
  onLateResolve?: (clusterId: string, resolvedName: string) => void;

  private readonly hints: HintTurns;

  private readonly matchToleranceMs: number;
  /** clusterId → name → votes. */
  private readonly votes = new Map<string, Map<string, number>>();
  /** clusterId → the name it was last given. */
  private readonly accepted = new Map<string, string>();

  constructor(cfg: ClusterNameBinderConfig = {}) {
    this.hints = new HintTurns(cfg);
    this.matchToleranceMs = cfg.matchToleranceMs ?? DEFAULT_MATCH_TOLERANCE_MS;
    this.onLateResolve = cfg.onLateResolve;
  }

  /** Record one platform hint. */
  recordHint(ev: HintEvent): void { this.hints.record(ev); }

  /** Resolve a turn to its speaker label: window match, else cluster vote, else the id. */
  resolve(commit: CommitInfo, opts: ResolveOptions = {}): ResolvedAttribution {
    const lit = this.matchWindow(commit);
    if (lit) {
      if (opts.recordVote ?? true) this.recordClusterVote(commit.clusterId, lit.name);
      return { speakerName: lit.name, source: 'window-match', confidence: lit.confidence };
    }
    const voted = this.clusterMajority(commit.clusterId);
    if (voted) return { speakerName: voted.name, source: 'cluster-vote', confidence: voted.confidence };
    return { speakerName: commit.clusterId, source: 'provisional-cluster-id', confidence: 0 };
  }

  /** The name lit during the turn with its confidence, or null. No vote, no fallback: for callers
   *  that treat "no confident hint" as unknown rather than inheriting an earlier name. */
  matchWindow(commit: CommitInfo): { name: string; confidence: number } | null {
    const turnMs = Math.max(1, commit.tEndMs - commit.tStartMs);
    const lit = [...this.litOver(commit)];
    if (lit.length === 0) return null;
    // The longest lit wins; within a tie, the one lit most recently.
    const best = lit.reduce((best, next) => {
      const lead = next[1].supportMs - best[1].supportMs;
      const wins = lead > RECENCY_TIE_MS || (lead >= -RECENCY_TIE_MS && next[1].lastStart > best[1].lastStart);
      return wins ? next : best;
    });
    const [name, winner] = best;
    const others = lit.filter((entry) => entry !== best).map(([, time]) => time);
    const coverage = Math.min(1, winner.supportMs / turnMs);
    const confidence = winner.supportMs / lit.reduce((sum, [, time]) => sum + time.supportMs, 0);
    if (winner.supportMs < Math.min(MIN_MATCH_SUPPORT_MS, turnMs * 0.8)) return null;
    if (coverage < MIN_MATCH_COVERAGE) return null;
    const trueTie = others.length === 1 && isTrueTie(winner, others[0], turnMs);
    if (!trueTie && confidence < MIN_MATCH_CONFIDENCE) return null;
    return { name, confidence: Math.min(coverage, confidence) };
  }

  /** The name lit last of those lit at `tMs`, or null, for hints that trail the audio by `lagMs`. */
  nameAt(tMs: number, lagMs: number): string | null { return this.hints.nameAt(tMs, lagMs); }

  /** The raw evidence over a turn: lit ms per name and each name's share, strongest first.
   *  Empty when nothing overlaps; it never invents a name. */
  support(commit: CommitInfo): { name: string; supportMs: number; share: number }[] {
    const lit = [...this.litOver(commit)];
    const total = lit.reduce((sum, [, time]) => sum + time.supportMs, 0);
    return lit
      .map(([name, { supportMs }]) => ({ name, supportMs, share: supportMs / total }))
      .sort((a, b) => b.supportMs - a.supportMs);
  }

  /** Count one vote for `speakerName` on this id. Fires `onLateResolve` when the id's accepted
   *  name changes (a challenger needs `NAME_SWITCH_MARGIN` votes over the current one). */
  recordClusterVote(clusterId: string, speakerName: string): void {
    let tally = this.votes.get(clusterId);
    if (!tally) this.votes.set(clusterId, tally = new Map());
    tally.set(speakerName, (tally.get(speakerName) ?? 0) + 1);

    const current = this.accepted.get(clusterId);
    const leader = this.clusterMajority(clusterId)?.name;
    if (!leader || leader === clusterId || leader === current) return;
    if (current !== undefined && tally.get(leader)! - (tally.get(current) ?? 0) < NAME_SWITCH_MARGIN) return;
    this.accepted.set(clusterId, leader);
    this.onLateResolve?.(clusterId, leader);
  }

  stats(): { hintTurns: Record<string, number>; clustersWithVotes: number; resolvedClusters: number } {
    return { hintTurns: this.hints.counts(), clustersWithVotes: this.votes.size, resolvedClusters: this.accepted.size };
  }

  private litOver(commit: CommitInfo): Map<string, LitTime> {
    return this.hints.litOver(commit.tStartMs, commit.tEndMs, this.matchToleranceMs, HINT_SUPPORT_SLACK_MS);
  }

  /** The id's majority name so far, with the majority's share as confidence. */
  private clusterMajority(clusterId: string): { name: string; confidence: number } | null {
    let leader = { name: '', votes: 0 };
    let total = 0;
    for (const [name, votes] of this.votes.get(clusterId) ?? []) {
      total += votes;
      if (votes > leader.votes) leader = { name, votes };
    }
    return leader.name ? { name: leader.name, confidence: leader.votes / total } : null;
  }
}

/** Were both names lit through the whole turn, equally, the winner more recently? */
function isTrueTie(winner: LitTime, other: LitTime, turnMs: number): boolean {
  const lit = (time: LitTime): boolean => time.litMs >= turnMs * TRUE_TIE_MIN_LIT;
  return winner.lastStart > other.lastStart && lit(winner) && lit(other)
    && Math.abs(winner.supportMs - other.supportMs) <= TRUE_TIE_SPREAD * Math.max(winner.supportMs, other.supportMs);
}
