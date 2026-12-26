/**
 * The segmentation model as a turn source: each boundary the model finds becomes a turn edge.
 *
 * It does not track which turn is open; the lane does. It is always kept warm, so falling back to it costs
 * nothing.
 */

import type {
  BoundarySource, BoundaryEvent, TurnCloseReason, TurnSource, TurnSourceCallbacks, TurnSourceHealth,
} from './turn-source.js';

const BOUNDARY_EDGES: Record<BoundaryEvent['kind'], { close?: TurnCloseReason; open: boolean }> = {
  'silence→speaker': { open: true },
  'speaker→speaker': { close: 'speaker-change', open: true },
  'speaker→silence': { close: 'silence', open: false },
  'overlap-onset': { close: 'overlap-edge', open: true },
  'overlap-offset': { close: 'overlap-edge', open: true },
};

export class PyannoteTurnSource implements TurnSource {
  readonly kind = 'pyannote' as const;
  private edges = 0;
  private segmenter: BoundarySource | null = null;
  private readonly inFlight = new Set<Promise<unknown>>();

  private constructor(private readonly cb: TurnSourceCallbacks, private readonly log: (msg: string) => void) {}

  static async create(
    cb: TurnSourceCallbacks,
    makeSegmenter: (onBoundary: (ev: BoundaryEvent) => void) => Promise<BoundarySource>,
    log: (msg: string) => void = () => {},
  ): Promise<PyannoteTurnSource> {
    const source = new PyannoteTurnSource(cb, log);
    source.segmenter = await makeSegmenter((ev) => source.onBoundary(ev));
    return source;
  }

  /** Hand one frame to the model. Not awaited: a slow model must not hold up capture. */
  onAudio(pcm: Float32Array, tsMs: number): void {
    const inference = this.segmenter?.appendFrame(pcm, tsMs);
    if (!inference) return;
    this.inFlight.add(inference);
    void inference
      .catch((e: any) => this.log(`segmenter error: ${e?.message}`))
      .finally(() => this.inFlight.delete(inference));
  }

  async settled(): Promise<void> {
    while (this.inFlight.size > 0) await Promise.allSettled([...this.inFlight]);
  }

  /** Nothing to close: the lane holds the open turn. */
  flush(): void {}

  reset(): void { try { this.segmenter?.reset(); } catch { /* the session is over */ } }

  health(): TurnSourceHealth { return { kind: this.kind, edges: this.edges }; }

  private onBoundary({ kind, tMs }: BoundaryEvent): void {
    const { close, open } = BOUNDARY_EDGES[kind];
    this.edges += (close ? 1 : 0) + (open ? 1 : 0);
    if (close) this.cb.turnClosed({ t0: tMs, t1: tMs, reason: close });
    if (open) this.cb.turnOpened({ t0: tMs });
  }
}
