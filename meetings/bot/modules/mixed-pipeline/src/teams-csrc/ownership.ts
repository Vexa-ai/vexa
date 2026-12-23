/**
 * When each source was audible, and whether a transcript row's time fits inside it.
 *
 * A confirmed row may leave a lane only if the transport says that lane's source was audible
 * then. A row that does not fit is refused, never moved to another lane.
 */
import type { TransportEvent } from '../turns/turn-source.js';

/** One stretch during which a source was audible. `endMs` is absent while it still is. */
export interface CsrcOwnershipInterval { startMs: number; endMs?: number }

/**
 * Does [startMs, endMs] fit inside what the source owned?
 *
 * Intervals closer than `bridgeGapMs` are joined first (a short off/on flicker is one stretch).
 * The row may start up to `lookbackMs` before the stretch, because transcribed speech can begin
 * before Teams reports the source active, and run up to `endSlackMs` past its end.
 */
export function spanFitsCsrcOwnership(
  intervals: CsrcOwnershipInterval[],
  startMs: number,
  endMs: number,
  lookbackMs = 600,
  endSlackMs = 400,
  bridgeGapMs = 1000,
): boolean {
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs < startMs) return false;
  const stretches: Array<{ startMs: number; endMs: number }> = [];
  for (const interval of intervals.slice().sort((a, b) => a.startMs - b.startMs)) {
    const end = interval.endMs ?? Infinity;
    const last = stretches[stretches.length - 1];
    if (last && interval.startMs <= last.endMs + bridgeGapMs) last.endMs = Math.max(last.endMs, end);
    else stretches.push({ startMs: interval.startMs, endMs: end });
  }
  return stretches.some((owned) => startMs >= owned.startMs - lookbackMs && endMs <= owned.endMs + endSlackMs);
}

/** The per-source record the check reads. */
export class OwnershipLog {
  private readonly bySource = new Map<number, CsrcOwnershipInterval[]>();

  /** A source went on (open a stretch unless one is open) or off (close the open one). */
  record(event: TransportEvent): void {
    let intervals = this.bySource.get(event.csrc);
    if (!intervals) this.bySource.set(event.csrc, intervals = []);
    const open = intervals.find((interval) => interval.endMs === undefined);
    if (event.active && !open) intervals.push({ startMs: event.tMs });
    if (!event.active && open) open.endMs = event.tMs;
  }

  /** A copy of the source's stretches, oldest first. */
  intervalsFor(csrc: number): CsrcOwnershipInterval[] {
    return (this.bySource.get(csrc) ?? []).map((interval) => ({ ...interval }));
  }
}
