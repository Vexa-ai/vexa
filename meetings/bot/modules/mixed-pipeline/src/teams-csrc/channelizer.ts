/**
 * Route one mixed audio stream onto a lane per transport source: each frame goes to the lanes of
 * the sources audible at that moment.
 *
 * It does not transcribe, name, segment or infer speakers. During overlap the waveform cannot be
 * separated: every audible lane receives the same frame.
 */
import type { TransportEvent } from '../turns/turn-source.js';

export interface TeamsCsrcVirtualFrame {
  /** The source id, stable for the life of the transport stream. */
  csrc: number;
  /** The original mixed PCM. During overlap the same frame goes to every audible lane. */
  pcm: Float32Array;
  /** Epoch ms, on the same clock as the source events. */
  tsMs: number;
  /** True when the frame was recovered from before the source's "on" event was seen. */
  backfilled: boolean;
}

export interface TeamsCsrcChannelizerOptions {
  /** Recover audio captured before a late "on" event. Default: 600 ms. */
  lookbackMs?: number;
  /** A new source nested inside an established one must survive this long before it owns a lane.
   *  If it goes quiet first while the established source continues, it was transport flicker and
   *  receives no audio. Its held onset is recovered when it is promoted. Default: 1500 ms. */
  flickerHoldMs?: number;
  onFrame: (frame: TeamsCsrcVirtualFrame) => void;
}

export interface TeamsCsrcChannelizerHealth {
  active: number;
  tracks: number;
  transitions: number;
  inputFrames: number;
  emittedFrames: number;
  backfilledFrames: number;
  maxConcurrency: number;
  provisional: number;
  suppressedFlickers: number;
  promotedAfterHold: number;
}

interface MixedFrame {
  id: number;
  pcm: Float32Array;
  tsMs: number;
}

/**
 * A source is `provisional` from its "on" event until the next audio frame commits it, or until
 * it has outlived the flicker hold; then it is `active` and receives every frame.
 *
 * Source events and audio arrive on independent callbacks, so the frame is the commit point:
 * events sharing a timestamp can arrive in any order, and nothing is routed from an event.
 */
export class TeamsCsrcChannelizer {
  private readonly lookbackMs: number;
  private readonly flickerHoldMs: number;
  private readonly onFrame: TeamsCsrcChannelizerOptions['onFrame'];
  private readonly active = new Set<number>();
  /** Source → when its "on" event said it began. */
  private readonly provisional = new Map<number, number>();
  private readonly seenTracks = new Set<number>();
  /** Source → the last frame its lane got, so that lookback never sends one twice. */
  private readonly lastEmittedFrame = new Map<number, number>();
  private readonly ring: MixedFrame[] = [];
  private nextFrameId = 0;
  private transitions = 0;
  private inputFrames = 0;
  private emittedFrames = 0;
  private backfilledFrames = 0;
  private maxConcurrency = 0;
  private suppressedFlickers = 0;
  private promotedAfterHold = 0;

  constructor(opts: TeamsCsrcChannelizerOptions) {
    this.lookbackMs = Math.max(0, opts.lookbackMs ?? 600);
    this.flickerHoldMs = Math.max(0, opts.flickerHoldMs ?? 1500);
    this.onFrame = opts.onFrame;
  }

  /** One mixed frame: commit pending sources, keep the frame in the ring, send it to every active lane. */
  feedAudio(pcm: Float32Array, tsMs: number): void {
    if (!Number.isFinite(tsMs)) return;
    // Before the new frame joins the ring: older frames then count as backfilled, this one as live.
    if (this.active.size === 0 && this.provisional.size > 0) {
      for (const [csrc, sinceMs] of [...this.provisional]) this.promote(csrc, sinceMs, false);
    }
    this.promoteSurvivors(tsMs);
    const frame: MixedFrame = { id: this.nextFrameId++, pcm, tsMs };
    this.inputFrames++;
    this.ring.push(frame);
    this.evictBefore(tsMs - this.lookbackMs - this.flickerHoldMs);
    for (const csrc of this.active) this.emit(csrc, frame, false);
  }

  /** A source went on or off. "On" makes it provisional; "off" before promotion is a suppressed flicker. */
  recordTransportEvent(ev: TransportEvent): void {
    if (!Number.isFinite(ev.csrc) || !Number.isFinite(ev.tMs)) return;
    this.transitions++;
    this.seenTracks.add(ev.csrc);

    if (ev.active) {
      if (!this.active.has(ev.csrc) && !this.provisional.has(ev.csrc)) this.provisional.set(ev.csrc, ev.tMs);
    } else if (this.provisional.delete(ev.csrc)) {
      this.suppressedFlickers++;
    } else {
      this.active.delete(ev.csrc);
    }
  }

  health(): TeamsCsrcChannelizerHealth {
    return {
      active: this.active.size,
      tracks: this.seenTracks.size,
      transitions: this.transitions,
      inputFrames: this.inputFrames,
      emittedFrames: this.emittedFrames,
      backfilledFrames: this.backfilledFrames,
      maxConcurrency: this.maxConcurrency,
      provisional: this.provisional.size,
      suppressedFlickers: this.suppressedFlickers,
      promotedAfterHold: this.promotedAfterHold,
    };
  }

  /** Promote provisional sources that have outlived the hold. */
  private promoteSurvivors(tsMs: number): void {
    for (const [csrc, sinceMs] of [...this.provisional]) {
      if (tsMs - sinceMs >= this.flickerHoldMs) this.promote(csrc, sinceMs, this.flickerHoldMs > 0);
    }
  }

  /** Make a source active and send it the ring frames since its onset, minus the lookback. */
  private promote(csrc: number, sinceMs: number, afterHold: boolean): void {
    this.provisional.delete(csrc);
    this.active.add(csrc);
    if (afterHold) this.promotedAfterHold++;
    this.maxConcurrency = Math.max(this.maxConcurrency, this.active.size);
    const onsetFloor = sinceMs - this.lookbackMs;
    for (const frame of this.ring) {
      if (frame.tsMs >= onsetFloor) this.emit(csrc, frame, true);
    }
  }

  private emit(csrc: number, frame: MixedFrame, backfilled: boolean): void {
    if (frame.id <= (this.lastEmittedFrame.get(csrc) ?? -1)) return;
    this.lastEmittedFrame.set(csrc, frame.id);
    this.emittedFrames++;
    if (backfilled) this.backfilledFrames++;
    this.onFrame({ csrc, pcm: frame.pcm, tsMs: frame.tsMs, backfilled });
  }

  /** Drop ring frames no lane can still need. */
  private evictBefore(floorMs: number): void {
    let drop = 0;
    while (drop < this.ring.length && this.ring[drop].tsMs < floorMs) drop++;
    if (drop > 0) this.ring.splice(0, drop);
  }
}
