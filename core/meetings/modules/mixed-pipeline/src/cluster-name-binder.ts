/**
 * ClusterNameBinder — converges two unreliable signals into speaker names:
 *
 *   1. The DIARIZER says WHEN the speaker changed (turn boundaries + stable
 *      per-session cluster ids). Cluster ids are PROVISIONAL — stable but
 *      meaningless ("speaker_0", "speaker_1", …).
 *   2. The platform UI says WHO is speaking around some wall-clock time, via
 *      one or more HINT streams, each with its own latency and failure modes:
 *        - 'dom-active'  : Zoom active-speaker DOM poll   (~250 ms lag, null
 *                          gaps between speakers, selector rot)
 *        - 'caption'     : Teams caption events           (~500–1500 ms lag,
 *                          flicker, absent when captions are off)
 *        - 'dom-outline' : Teams voice-outline transitions (~200 ms lag,
 *                          flicker, vanishes when video tiles change)
 *
 * Resolution per diarizer commit (generalized verbatim from the pack's
 * TeamsAttributor — pack-msteams-diarization-cutover #394):
 *
 *   a. WINDOW MATCH: find hint turns whose lag-shifted [tStart, tEnd] overlap
 *      the commit's [tStart, tEnd]; the name with the most overlap-ms wins.
 *   b. CLUSTER VOTE: no overlap → majority of names previously resolved for
 *      this cluster id (a cluster keeps its identity through hint gaps).
 *   c. PROVISIONAL: neither → publish the cluster id itself; when a later
 *      commit resolves the cluster, `onLateResolve` fires so the caller runs
 *      speakerManager.updateSpeakerName(clusterId, realName) and the already-
 *      published segments self-correct (stable segment_id + collector UPSERT).
 *
 * Hint turn model: a hint event marks the START of that name's turn; the turn
 * ends at the next hint of the same kind (any name), at an explicit end event
 * (`isEnd`), or after MAX_TURN_MS. This is exactly the caption-log model from
 * the pack, applied uniformly to every hint kind.
 */

export type HintKind = 'dom-active' | 'caption' | 'dom-outline';

/** Per-kind lag: how far the UI signal trails the actual audio (ms). Hint
 *  timestamps are shifted back by this amount before matching. */
const KIND_LAG_MS: Record<HintKind, number> = {
  'dom-active': 250,
  'caption': 1000,
  'dom-outline': 200,
};

const envNumber = (name: string, fallback: number): number => {
  const raw = typeof process !== 'undefined' ? process.env?.[name] : undefined;
  const n = raw !== undefined ? Number(raw) : NaN;
  return Number.isFinite(n) ? n : fallback;
};
/** How long an OPEN hint turn (no successor / no explicit end) stays valid past
 *  its start. The capture layer re-asserts the active speaker every ~2s (the Zoom/
 *  Teams heartbeat), so a speaker who is STILL talking keeps refreshing this window;
 *  one who STOPPED decays after this grace and no longer out-votes the new speaker.
 *  Must exceed the heartbeat interval (tolerate a missed beat) — 2× = 4s. This is
 *  what gives a NEW active speaker priority over the previous one's lingering hint. */
const OPEN_TURN_GRACE_MS = envNumber('VEXA_OPEN_TURN_GRACE_MS', 4000);
const DEFAULT_MATCH_TOLERANCE_MS = envNumber('VEXA_MATCH_TOLERANCE_MS', 2500);
/** Overlap difference (ms) within which two candidate names count as a "tie" and
 *  recency decides — prevents a previous speaker's still-open hint turn from
 *  out-voting the current speaker before the latter's own hint has accumulated. */
const RECENCY_TIE_MS = 1000;
/** A TRUE tie, the only one that may skip the confidence floor: exactly two names, each lit for
 *  at least TRUE_TIE_MIN_LIT of the commit itself (no slack), their supports within TRUE_TIE_SPREAD. */
const TRUE_TIE_MIN_LIT = 0.9;
const TRUE_TIE_SPREAD = 0.1;
const DEFAULT_HINT_LOG_LIMIT = 2000;
/** Vote-count lead a challenger name needs over the cluster's current name to
 *  flip it — hysteresis against hint flicker (continuous re-resolve). */
const NAME_SWITCH_MARGIN = envNumber('VEXA_NAME_SWITCH_MARGIN', 2);
/** A hint must cover enough of the actual commit span before it is allowed to
 *  name a turn. The ±match tolerance decides which hint turns are candidates,
 *  but support is measured mostly inside the speech span so a stale/incorrect UI
 *  switch near the edge cannot win solely because it was the only hint present. */
const MIN_MATCH_COVERAGE = envNumber('VEXA_HINT_MIN_COVERAGE', 0.35);
const MIN_MATCH_SUPPORT_MS = envNumber('VEXA_HINT_MIN_SUPPORT_MS', 450);
const MIN_MATCH_CONFIDENCE = envNumber('VEXA_HINT_MIN_CONFIDENCE', 0.6);
const HINT_SUPPORT_SLACK_MS = envNumber('VEXA_HINT_SUPPORT_SLACK_MS', 500);
/** Active-speaker FLICKER debounce. A hint turn that opened AND closed in less than
 *  this window is a transient — a noise burst lighting a tile, a UI blip — never a real
 *  speaking turn. Counting its overlap lets it hijack attribution mid-utterance (the
 *  reproduced spk-Denis steal). So a CLOSED turn shorter than this contributes no
 *  overlap and no vote. OPEN (still-lit) turns are exempt — a speaker who is still
 *  talking keeps the tile lit and the heartbeat re-asserts it every ~2s, so legit turns
 *  always close well above this floor. Tunable via VEXA_FLICKER_MIN_MS. */
const FLICKER_MIN_MS = Number((typeof process !== 'undefined' && process.env?.VEXA_FLICKER_MIN_MS) || 1000);

export interface HintEvent {
  /** Display name from the platform UI. */
  name: string;
  /** Wall-clock ms when the signal was observed (same timebase as commits). */
  tMs: number;
  kind: HintKind;
  /** Explicit turn end (e.g. Teams SPEAKER_END). Ends the name's open turn
   *  instead of starting a new one. */
  isEnd?: boolean;
}

export interface CommitInfo {
  /** Diarizer's provisional cluster id — stable per-session. */
  clusterId: string;
  /** Audio-time start/end of the commit, wall-clock ms. */
  tStartMs: number;
  tEndMs: number;
}

export interface ResolvedAttribution {
  /** Real display name, or the cluster id itself (provisional). */
  speakerName: string;
  source: 'window-match' | 'cluster-vote' | 'provisional-cluster-id';
  /** 1.0-ish for unambiguous window matches; lower for vote majorities; 0 provisional. */
  confidence: number;
}

export interface ClusterNameBinderConfig {
  /** Override per-kind lag (ms). Merged over defaults. */
  kindLagMs?: Partial<Record<HintKind, number>>;
  /** ± slack added to the commit window when scanning hints. */
  matchToleranceMs?: number;
  /** Max hint turns retained per kind. */
  hintLogLimit?: number;
  /** Fired when a cluster that published provisionally gains a majority name.
   *  Caller runs speakerManager.updateSpeakerName(clusterId, name) — idempotent. */
  onLateResolve?: (clusterId: string, resolvedName: string) => void;
}

export interface ResolveOptions {
  recordVote?: boolean;
}

interface HintTurn {
  name: string;
  /** Lag-corrected start (ms). */
  tStartMs: number;
  /** Lag-corrected end; undefined while the turn is open. */
  tEndMs?: number;
}

export class ClusterNameBinder {
  private readonly lag: Record<HintKind, number>;
  private readonly matchToleranceMs: number;
  private readonly hintLogLimit: number;
  /** Fires on EVERY accepted (hysteresis-cleared) cluster-name change — the
   *  caller repaints that cluster's pending + published segments. Settable post-
   *  construction (the host wires it after creating the binder as a field). */
  onLateResolve?: (clusterId: string, resolvedName: string) => void;

  /** Per-kind turn logs (append-only, trimmed to hintLogLimit). */
  private turns = new Map<HintKind, HintTurn[]>();

  private clusterLastResolvedName = new Map<string, string>();
  private clusterVoteHistory = new Map<string, Map<string, number>>();

  constructor(cfg: ClusterNameBinderConfig = {}) {
    this.lag = { ...KIND_LAG_MS, ...(cfg.kindLagMs || {}) };
    this.matchToleranceMs = cfg.matchToleranceMs ?? DEFAULT_MATCH_TOLERANCE_MS;
    this.hintLogLimit = cfg.hintLogLimit ?? DEFAULT_HINT_LOG_LIMIT;
    this.onLateResolve = cfg.onLateResolve;
  }

  /** Record one platform hint event. MULTI-SPEAKER: hint turns are per-NAME and may
   *  overlap — several speakers can be active at once (Teams lights multiple blue
   *  squares; the heartbeat re-asserts each). A hint refreshes only ITS OWN name's
   *  open turn; other speakers' turns stay open so none is lost when several queue
   *  or overlap. Stopped speakers fall away via `isEnd` or OPEN_TURN_GRACE_MS. */
  recordHint(ev: HintEvent): void {
    if (!ev.name && !ev.isEnd) return;
    let log = this.turns.get(ev.kind);
    if (!log) { log = []; this.turns.set(ev.kind, log); }
    const t = ev.tMs - this.lag[ev.kind];

    if (ev.isEnd) {
      // Close this name's open turn (or the latest open one if no name was given).
      for (let i = log.length - 1; i >= 0; i--) {
        const turn = log[i];
        if (turn.tEndMs !== undefined) continue;
        if (!ev.name || turn.name === ev.name) { turn.tEndMs = t; if (ev.name) break; }
      }
      return;
    }
    // Refresh THIS name's open turn (close + reopen so its window stays fresh against
    // the grace), leaving OTHER names' open turns untouched → concurrent speakers.
    for (let i = log.length - 1; i >= 0; i--) {
      const turn = log[i];
      if (turn.name === ev.name && turn.tEndMs === undefined) { turn.tEndMs = t; break; }
    }
    log.push({ name: ev.name, tStartMs: t });
    if (log.length > this.hintLogLimit) log.splice(0, log.length - this.hintLogLimit);
  }

  /** Resolve a diarizer commit to its final speaker name. */
  resolve(commit: CommitInfo, opts: ResolveOptions = {}): ResolvedAttribution {
    const recordVote = opts.recordVote ?? true;
    const winnerByOverlap = this.windowMatch(commit);
    if (winnerByOverlap) {
      if (recordVote) this.recordClusterVote(commit.clusterId, winnerByOverlap.name);
      return { speakerName: winnerByOverlap.name, source: 'window-match', confidence: winnerByOverlap.confidence };
    }
    const winnerByVote = this.clusterMajority(commit.clusterId);
    if (winnerByVote) {
      return { speakerName: winnerByVote.name, source: 'cluster-vote', confidence: winnerByVote.confidence };
    }
    return { speakerName: commit.clusterId, source: 'provisional-cluster-id', confidence: 0 };
  }

  recordClusterVote(clusterId: string, speakerName: string): void {
    this.updateClusterVote(clusterId, speakerName);
  }

  /** Pure window-match — the name lit DURING the commit window (with confidence),
   *  or null. No cluster-vote, no vote accumulation, no provisional fallback. For
   *  per-segment "unknown until a confident hint matches" binding (rotating gmeet
   *  channels): callers treat a low/no-confidence result as UNKNOWN rather than
   *  inheriting a stale channel name. */
  matchWindow(commit: CommitInfo): { name: string; confidence: number } | null {
    return this.windowMatch(commit);
  }

  /** The raw hint evidence over a commit window: how many ms each name's tile was lit inside
   *  it, strongest first, with each name's SHARE of the total lit time. This is what
   *  `windowMatch` aggregates before applying its accept gates. It is exposed because a caller
   *  about to attribute an otherwise-UNNAMEABLE turn should consult the accumulated evidence
   *  rather than whichever tile happened to light most recently. Returns [] when nothing
   *  overlaps the window — it never invents a name. */
  support(commit: CommitInfo): { name: string; supportMs: number; share: number }[] {
    const agg = this.aggregate(commit);
    let total = 0;
    for (const a of agg.values()) total += a.supportMs;
    return [...agg.entries()]
      .map(([name, a]) => ({ name, supportMs: a.supportMs, share: total > 0 ? a.supportMs / total : 0 }))
      .sort((a, b) => b.supportMs - a.supportMs);
  }

  /** Per-name lit-time over the commit window (± tolerance/support slack), flicker-debounced. */
  private aggregate(commit: CommitInfo): Map<string, { ms: number; supportMs: number; lastStart: number; litMs: number }> {
    const windowStart = commit.tStartMs - this.matchToleranceMs;
    const windowEnd = commit.tEndMs + this.matchToleranceMs;
    const supportStart = commit.tStartMs - HINT_SUPPORT_SLACK_MS;
    const supportEnd = commit.tEndMs + HINT_SUPPORT_SLACK_MS;
    const commitEnd = Math.max(commit.tEndMs, commit.tStartMs + 1);
    const agg = new Map<string, { ms: number; supportMs: number; lastStart: number; litMs: number }>();

    for (const log of this.turns.values()) {
      for (const turn of log) {
        // FLICKER DEBOUNCE: a closed turn shorter than the window is a transient (noise
        // burst / UI blip), never a real turn — skip it so it can't steal a segment.
        if (turn.tEndMs !== undefined && turn.tEndMs - turn.tStartMs < FLICKER_MIN_MS) continue;
        const turnEnd = turn.tEndMs ?? (turn.tStartMs + OPEN_TURN_GRACE_MS);
        const o = Math.max(0, Math.min(turnEnd, windowEnd) - Math.max(turn.tStartMs, windowStart));
        if (o <= 0) continue;
        const support = Math.max(0, Math.min(turnEnd, supportEnd) - Math.max(turn.tStartMs, supportStart));
        if (support <= 0) continue;
        const a = agg.get(turn.name) ?? { ms: 0, supportMs: 0, lastStart: -Infinity, litMs: 0 };
        a.ms += o; a.supportMs += support; a.lastStart = Math.max(a.lastStart, turn.tStartMs);
        a.litMs += Math.max(0, Math.min(turnEnd, commitEnd) - Math.max(turn.tStartMs, commit.tStartMs));
        agg.set(turn.name, a);
      }
    }
    return agg;
  }

  private windowMatch(commit: CommitInfo): { name: string; confidence: number } | null {
    const commitDur = Math.max(1, commit.tEndMs - commit.tStartMs);
    const agg = this.aggregate(commit);
    if (agg.size === 0) return null;

    // Most overlap-ms wins; on a near-tie (within RECENCY_TIE_MS) the MORE RECENT
    // hint wins — so a previous speaker's still-open turn can't out-vote the speaker
    // who actually just started.
    let best: { name: string; ms: number; supportMs: number; lastStart: number; litMs: number } | null = null;
    let totalSupportMs = 0;
    for (const [name, a] of agg) {
      totalSupportMs += a.supportMs;
      if (!best) { best = { name, ...a }; continue; }
      if (a.supportMs > best.supportMs + RECENCY_TIE_MS) best = { name, ...a };
      else if (a.supportMs >= best.supportMs - RECENCY_TIE_MS && a.lastStart > best.lastStart) best = { name, ...a };
    }
    if (!best) return null;
    // Two speakers lit through the whole commit split the support evenly, so confidence is
    // ~0.5 and the floor below would refuse the name recency has just picked (Zoom, #1723:
    // conf=0.50, candidates=2). Only that true tie is exempt from the floor. A handover, where
    // one tile goes dark as the next lights, is not one: the commit belongs to the first
    // speaker, and naming the second would put words under the wrong name.
    const winner = best;
    const others = [...agg.entries()].filter(([name]) => name !== winner.name).map(([, a]) => a);
    const spansCommit = (litMs: number): boolean => litMs >= commitDur * TRUE_TIE_MIN_LIT;
    const recencySeparated = others.length === 1
      && winner.lastStart > others[0].lastStart
      && spansCommit(winner.litMs) && spansCommit(others[0].litMs)
      && Math.abs(winner.supportMs - others[0].supportMs) <= TRUE_TIE_SPREAD * Math.max(winner.supportMs, others[0].supportMs);
    const coverage = Math.min(1, best.supportMs / commitDur);
    const confidence = totalSupportMs > 0 ? best.supportMs / totalSupportMs : 0;
    const requiredSupport = Math.min(MIN_MATCH_SUPPORT_MS, commitDur * 0.8);
    if (best.supportMs < requiredSupport) return null;
    if (coverage < MIN_MATCH_COVERAGE) return null;
    if (!recencySeparated && confidence < MIN_MATCH_CONFIDENCE) return null;
    return { name: best.name, confidence: Math.min(coverage, confidence) };
  }

  private clusterMajority(clusterId: string): { name: string; confidence: number } | null {
    const tally = this.clusterVoteHistory.get(clusterId);
    if (!tally || tally.size === 0) return null;
    let bestName = '';
    let bestCount = 0;
    let total = 0;
    for (const [name, count] of tally) {
      total += count;
      if (count > bestCount) { bestCount = count; bestName = name; }
    }
    if (!bestName) return null;
    return { name: bestName, confidence: total > 0 ? bestCount / total : 0 };
  }

  private updateClusterVote(clusterId: string, speakerName: string): void {
    if (!this.clusterVoteHistory.has(clusterId)) this.clusterVoteHistory.set(clusterId, new Map());
    const tally = this.clusterVoteHistory.get(clusterId)!;
    tally.set(speakerName, (tally.get(speakerName) ?? 0) + 1);

    const prev = this.clusterLastResolvedName.get(clusterId);
    const majority = this.clusterMajority(clusterId);
    if (!majority || majority.name === clusterId || majority.name === prev) return;

    // Continuous re-resolve with HYSTERESIS: the cluster's name may change as
    // evidence accumulates, but only flip when the new winner leads the current
    // name by a clear margin — otherwise noisy/lagging hints thrash A→B→A.
    // Fires onLateResolve on EVERY accepted change (first resolution included),
    // so the caller repaints the cluster's pending + published segments live.
    const prevVotes = prev ? (tally.get(prev) ?? 0) : 0;
    const winnerVotes = tally.get(majority.name) ?? 0;
    const firstResolution = prev === undefined || prev === clusterId;
    if (firstResolution || winnerVotes - prevVotes >= NAME_SWITCH_MARGIN) {
      this.clusterLastResolvedName.set(clusterId, majority.name);
      this.onLateResolve?.(clusterId, majority.name);
    }
  }

  /** Diagnostics for telemetry. */
  stats(): { hintTurns: Record<string, number>; clustersWithVotes: number; resolvedClusters: number } {
    const hintTurns: Record<string, number> = {};
    for (const [kind, log] of this.turns) hintTurns[kind] = log.length;
    return {
      hintTurns,
      clustersWithVotes: this.clusterVoteHistory.size,
      resolvedClusters: this.clusterLastResolvedName.size,
    };
  }

  reset(): void {
    this.turns.clear();
    this.clusterLastResolvedName.clear();
    this.clusterVoteHistory.clear();
  }
}
