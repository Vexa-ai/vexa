/** Finds the rows around a moment without reading the whole meeting. */
import { areNeighbours, NEIGHBOUR_MS, type Stretch } from './doubled-words.js';

const CELL_MS = 10_000;

export class RowsByTime<Row extends Stretch & { segmentId: string }> {
  private readonly rows = new Map<string, Row>();
  /** Every ten seconds of the meeting → the ids of the rows that touch them. */
  private readonly cells = new Map<number, Set<string>>();

  get(segmentId: string): Row | undefined { return this.rows.get(segmentId); }

  values(): IterableIterator<Row> { return this.rows.values(); }

  set(row: Row): void {
    const before = this.rows.get(row.segmentId);
    this.rows.set(row.segmentId, row);
    if (before?.startMs === row.startMs && before.endMs === row.endMs) return;
    if (before) this.leaveCells(before);
    for (const cell of cellsOf(row)) this.cells.set(cell, (this.cells.get(cell) ?? new Set()).add(row.segmentId));
  }

  delete(segmentId: string): void {
    const row = this.rows.get(segmentId);
    this.rows.delete(segmentId);
    if (row) this.leaveCells(row);
  }

  /** The rows that are neighbours of `stretch`. */
  around({ startMs, endMs }: Stretch): Row[] {
    const ids = new Set(cellsOf({ startMs: startMs - NEIGHBOUR_MS, endMs: endMs + NEIGHBOUR_MS })
      .flatMap((cell) => [...this.cells.get(cell) ?? []]));
    return [...ids].map((id) => this.rows.get(id)!).filter((row) => areNeighbours(row, { startMs, endMs }));
  }

  private leaveCells(row: Row): void {
    for (const cell of cellsOf(row)) {
      const ids = this.cells.get(cell);
      ids?.delete(row.segmentId);
      if (ids?.size === 0) this.cells.delete(cell);
    }
  }
}

function cellsOf({ startMs, endMs }: Stretch): number[] {
  const first = Math.floor(startMs / CELL_MS);
  return Array.from({ length: Math.floor(endMs / CELL_MS) - first + 1 }, (_, i) => first + i);
}
