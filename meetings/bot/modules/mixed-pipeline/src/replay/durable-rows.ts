/**
 * The rows a collector would hold after a run: the lane's publish calls applied the way the bot and the
 * collector apply them, an upsert on the segment id and a retraction of drafts that vanish.
 *
 * Both replay tools publish into this, so "how many rows, under which name" is counted one way.
 */
import type { ChunkedTranscriberCallbacks, ChunkSegment } from '../transcriber/chunked-transcriber.js';

export interface DurableRow { speaker: string; text: string; startMs: number; endMs: number }

export class DurableRows {
  /** Segment id → the row that survives. */
  readonly rows = new Map<string, DurableRow>();
  /** Every row of every publish call, in order. */
  readonly writes: Array<{ id: string; speaker: string; text: string; completed: boolean }> = [];
  /** Drafts removed because a later draft set no longer had them. */
  retracted = 0;
  renames = 0;
  private drafts = new Set<string>();

  /** The four publish callbacks of the lane, bound to this store. */
  sink(): Pick<ChunkedTranscriberCallbacks, 'publish' | 'publishPending' | 'clearPending' | 'rename'> {
    return {
      publish: (speaker, confirmed, pending) => {
        this.upsert(speaker, confirmed, true);
        this.replaceDrafts(speaker, pending ?? []);
      },
      publishPending: (speaker, pending) => this.replaceDrafts(speaker, pending),
      clearPending: () => this.replaceDrafts('', []),
      rename: (_from, to, segments) => {
        this.renames++;
        this.upsert(to, segments, true);
      },
    };
  }

  /** Rows in time order. */
  byTime(): Array<DurableRow & { id: string }> {
    return [...this.rows].map(([id, row]) => ({ id, ...row })).sort((a, b) => a.startMs - b.startMs);
  }

  private upsert(speaker: string, segments: ChunkSegment[], completed: boolean): void {
    for (const { segmentId, text, startMs, endMs } of segments) {
      this.writes.push({ id: segmentId, speaker, text, completed });
      this.rows.set(segmentId, { speaker, text, startMs, endMs });
    }
  }

  /** A draft set replaces the previous one: ids no longer present are removed. */
  private replaceDrafts(speaker: string, pending: ChunkSegment[]): void {
    const next = new Set(pending.map((segment) => segment.segmentId));
    for (const id of this.drafts) {
      if (next.has(id)) continue;
      this.rows.delete(id);
      this.retracted++;
    }
    this.drafts = next;
    this.upsert(speaker, pending, false);
  }
}

/** A name that means "we do not know": "Speaker", "Speaker A", a segmentation id. */
export function isUnattributed(speaker: string): boolean {
  return speaker === 'Speaker' || /^seg_\d+$/.test(speaker) || /^Speaker [A-Z]+$/.test(speaker);
}
