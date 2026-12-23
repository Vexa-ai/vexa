/**
 * Bind opaque audio sources to names by how their activity agrees over a whole call.
 *
 * It takes intervals and returns bindings; nothing here knows a platform, a source id or a tile.
 * Three properties:
 *   - the UI's lag is scanned, not assumed: it differs from meeting to meeting;
 *   - a name belongs to at most one source, the one holding the clear majority of that name's
 *     co-activity; each source taking its own best answer would name two people identically;
 *   - below the margin it returns nothing for that source, and the caller keeps a placeholder.
 */

/** A half-open interval [start, end) during which something was true. */
export interface Interval {
  start: number;
  end: number;
  /** Relative importance, if the sensor supplied one (an audio level). Absent means 1. */
  weight?: number;
}

export interface CorrelatorOptions {
  /** Lags (ms) to try when shifting name intervals back onto the source timeline. The winner is
   *  the lag with the most total agreement across every source. */
  lagsMs?: number[];
  /** Share of a source's own co-activity its winner must hold. Default 0.6. */
  minShare?: number;
  /** Share of a name's total co-activity the winning source must hold. Default 0.7. */
  minOwnerShare?: number;
  /** Percentage points the winner must lead the runner-up by, of the source's own total. */
  minMarginPct?: number;
  /** Total co-activity (ms) a binding needs before it is considered at all. */
  minSupportMs?: number;
}

const DEFAULT_LAGS = [-1000, -500, -250, 0, 250, 500, 750, 1000, 1250, 1500, 2000, 2500, 3000];

export interface Binding {
  sourceId: string;
  name: string;
  /** Co-activity, ms, at the chosen lag. */
  supportMs: number;
  /** Winner's share of this source's co-activity. */
  share: number;
  /** Winner's share of this name's co-activity across all sources. */
  ownerShare: number;
  /** Percentage-point lead over the runner-up. */
  marginPct: number;
}

/** Why a source with co-activity got no name. */
export type CorrelationRefusal = 'below-share' | 'below-margin' | 'name-taken' | 'below-support';

export interface CorrelationResult {
  /** The lag (ms) that maximised agreement: a property of the meeting, not a constant. */
  lagMs: number;
  bindings: Binding[];
  refused: Array<{ sourceId: string; reason: CorrelationRefusal }>;
  /** The full scored matrix at the chosen lag (source → name → ms), for reading a run afterwards. */
  matrix: Record<string, Record<string, number>>;
}

/**
 * Correlate audio sources against named UI activity.
 *
 * @param sources  sourceId → intervals during which that source was audible
 * @param names    name → intervals during which the UI showed that person active
 */
export function correlateSourcesToNames(
  sources: Record<string, Interval[]>,
  names: Record<string, Interval[]>,
  opts: CorrelatorOptions = {},
): CorrelationResult {
  const lags = opts.lagsMs ?? DEFAULT_LAGS;
  const minShare = opts.minShare ?? 0.6;
  const minOwnerShare = opts.minOwnerShare ?? 0.7;
  const minMarginPct = opts.minMarginPct ?? 10;
  const minSupportMs = opts.minSupportMs ?? 1500;

  const sourceIds = Object.keys(sources);
  const nameKeys = Object.keys(names);
  if (sourceIds.length === 0 || nameKeys.length === 0) {
    return { lagMs: 0, bindings: [], refused: [], matrix: {} };
  }

  // Scan the lag. One lag for all sources: with one each, every source would pick the shift that flatters
  // its own best guess.
  let bestLag = lags[0];
  let bestScore = -1;
  let bestMatrix: Record<string, Record<string, number>> = {};
  for (const lag of lags) {
    const shifted: Record<string, Interval[]> = {};
    for (const n of nameKeys) shifted[n] = shift(names[n], lag);
    const matrix: Record<string, Record<string, number>> = {};
    let score = 0;
    for (const s of sourceIds) {
      matrix[s] = {};
      let best = 0;
      for (const n of nameKeys) {
        const v = overlap(sources[s], shifted[n]);
        matrix[s][n] = v;
        if (v > best) best = v;
      }
      score += best;
    }
    if (score > bestScore) { bestScore = score; bestLag = lag; bestMatrix = matrix; }
  }

  // Assign the strongest (source, name) pairs first, so that a weak claim never takes a name a stronger one
  // needs.
  const pairs: Array<{ s: string; n: string; v: number }> = [];
  for (const s of sourceIds) for (const n of nameKeys) pairs.push({ s, n, v: bestMatrix[s][n] });
  pairs.sort((a, b) => b.v - a.v);

  const nameTotal: Record<string, number> = {};
  for (const n of nameKeys) nameTotal[n] = sourceIds.reduce((acc, s) => acc + bestMatrix[s][n], 0);
  const sourceTotal: Record<string, number> = {};
  for (const s of sourceIds) sourceTotal[s] = nameKeys.reduce((acc, n) => acc + bestMatrix[s][n], 0);

  const bindings: Binding[] = [];
  const refused: CorrelationResult['refused'] = [];
  const takenName = new Set<string>();
  const boundSource = new Set<string>();

  for (const { s, n, v } of pairs) {
    if (boundSource.has(s)) continue;
    if (v <= 0) continue;
    const rest = nameKeys.filter((x) => x !== n).map((x) => bestMatrix[s][x]);
    const runnerUp = rest.length ? Math.max(...rest) : 0;
    const share = sourceTotal[s] > 0 ? v / sourceTotal[s] : 0;
    const ownerShare = nameTotal[n] > 0 ? v / nameTotal[n] : 0;
    const marginPct = sourceTotal[s] > 0 ? ((v - runnerUp) / sourceTotal[s]) * 100 : 0;

    if (takenName.has(n)) { refused.push({ sourceId: s, reason: 'name-taken' }); continue; }
    if (v < minSupportMs) { refused.push({ sourceId: s, reason: 'below-support' }); boundSource.add(s); continue; }
    if (share < minShare || ownerShare < minOwnerShare) { refused.push({ sourceId: s, reason: 'below-share' }); boundSource.add(s); continue; }
    if (marginPct < minMarginPct) { refused.push({ sourceId: s, reason: 'below-margin' }); boundSource.add(s); continue; }

    bindings.push({ sourceId: s, name: n, supportMs: v, share, ownerShare, marginPct });
    takenName.add(n);
    boundSource.add(s);
  }

  return { lagMs: bestLag, bindings, refused, matrix: bestMatrix };
}

/** Weighted time two interval lists are both true. */
function overlap(a: Interval[], b: Interval[]): number {
  let total = 0;
  for (const x of a) {
    for (const y of b) {
      const lo = Math.max(x.start, y.start);
      const hi = Math.min(x.end, y.end);
      if (hi > lo) total += (hi - lo) * (x.weight ?? 1) * (y.weight ?? 1);
    }
  }
  return total;
}

const shift = (iv: Interval[], by: number): Interval[] =>
  iv.map((x) => ({ start: x.start - by, end: x.end - by, weight: x.weight }));
