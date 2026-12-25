/**
 * When each source was audible, and whether a transcript row's time fits inside it.
 *
 * A confirmed row may leave a lane only if the transport says that lane's source was audible
 * then. A row that does not fit is refused, never moved to another lane.
 */
import type { TransportEvent } from '../turns/index.js';

/** One stretch during which a source was audible. `endMs` is absent while it still is. */
export interface CsrcOwnershipInterval { startMs: number; endMs?: number }

/** The audio a turn received, first sample to last. */
export interface TurnAudio { startMs: number; endMs: number }

/** Why a row does not fit, and by how much. */
export interface OwnershipMisfit {
  reason: 'source-never-audible' | 'starts-before-source' | 'ends-after-source';
  /** How far past the tolerance the row reaches; 0 when there is nothing to measure against. */
  overMs: number;
}

/**
 * Why a row at [startMs, endMs] does not fit what the source owned during its turn; undefined when it fits.
 *
 * The turn decides which pauses it spans: every interval its audio touched is one stretch, whatever
 * lies between them. A second limit on pauses here would refuse a turn the lane had kept whole.
 * The row may start up to `lookbackMs` before the stretch, because transcribed speech can begin
 * before Teams reports the source active, and run up to `endSlackMs` past its end.
 */
export function ownershipMisfit(
  intervals: CsrcOwnershipInterval[],
  turnAudio: TurnAudio,
  startMs: number,
  endMs: number,
  lookbackMs = 600,
  endSlackMs = 400,
): OwnershipMisfit | undefined {
  const touched = intervals.filter((interval) =>
    interval.startMs <= turnAudio.endMs && (interval.endMs ?? Infinity) >= turnAudio.startMs);
  if (touched.length === 0) return { reason: 'source-never-audible', overMs: 0 };
  const earlyMs = Math.min(...touched.map((interval) => interval.startMs)) - lookbackMs - startMs;
  if (earlyMs > 0) return { reason: 'starts-before-source', overMs: earlyMs };
  const lateMs = Math.max(startMs, endMs) - Math.max(...touched.map((interval) => interval.endMs ?? Infinity)) - endSlackMs;
  if (lateMs > 0) return { reason: 'ends-after-source', overMs: lateMs };
  return undefined;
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

  /** When the source really sounded: Teams' "off" is concluded only `quietMs` after the last sound. */
  soundingFor(csrc: number, quietMs: number): Array<{ startMs: number; endMs: number }> {
    return (this.bySource.get(csrc) ?? []).map(({ startMs, endMs }) =>
      ({ startMs, endMs: Math.max(startMs, (endMs ?? Infinity) - quietMs) }));
  }

  /** A copy of the source's stretches, oldest first. */
  intervalsFor(csrc: number): CsrcOwnershipInterval[] {
    return (this.bySource.get(csrc) ?? []).map((interval) => ({ ...interval }));
  }
}
