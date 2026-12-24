/** What went out under which name, per turn, so a name that arrives late repaints it in place. */

import type { ChunkedTranscriberCallbacks, ChunkSegment } from './callbacks.js';

/** False for a turn's own id, which stands in for a name until there is one. */
export const isRealName = (name: string): boolean => !!name && !/^seg_\d+$/.test(name);

export class Published {
  /** The last real name published, and where its audio ended. */
  lastSpeaker: { name: string; endMs: number } | null = null;
  private readonly segments = new Map<string, ChunkSegment[]>();
  private readonly names = new Map<string, string>();

  constructor(
    private readonly cb: ChunkedTranscriberCallbacks,
    /** Is `segment` known to be `name`'s, whatever its turn is called? */
    private readonly isKnownFor: (segment: ChunkSegment, name: string) => boolean,
  ) {}

  /** `segments` of turn `clusterId` went out under `name`. */
  remember(clusterId: string, name: string, segments: ChunkSegment[]): void {
    this.names.set(clusterId, name);
    const known = this.segments.get(clusterId);
    if (known) known.push(...segments);
    else this.segments.set(clusterId, [...segments]);
  }

  /** The turn that spoke last, for telling a quick reply from a tile that flipped. */
  noteSpeaker(name: string, endMs: number): void {
    if (isRealName(name)) this.lastSpeaker = { name, endMs };
  }

  /** Give the turn another name. A segment known to be the old name's keeps it for good. Returns how many published
   *  segments were repainted. */
  rename(clusterId: string, name: string): number {
    const old = this.names.get(clusterId) ?? clusterId;
    this.names.set(clusterId, name);
    if (old === name) return 0;
    const segments = this.segments.get(clusterId)?.filter((segment) => !this.isKnownFor(segment, old));
    if (!segments) return 0;
    this.segments.set(clusterId, segments);
    if (!segments.length) return 0;
    this.cb.rename(old, name, segments);
    return segments.length;
  }
}
