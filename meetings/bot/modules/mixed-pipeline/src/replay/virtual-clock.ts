/**
 * A clock driven by a tape instead of by the wall, so a replay runs the lane's heartbeat at the
 * tape's own times and finishes in seconds.
 *
 * The lane is asynchronous: a heartbeat queues work that finishes later. Each step therefore
 * waits for the lane to settle before the next heartbeat fires, or the replay would run against a
 * state a live meeting never had.
 */
export interface VirtualClockOptions {
  /** Where the clock starts: the tape's first timestamp. */
  startMs: number;
  /** Let the lane settle. Called after every heartbeat. */
  drain: () => Promise<void>;
}

interface Heartbeat { fn: () => void; everyMs: number; nextAt: number }

export class VirtualClock {
  private t: number;
  private fired = 0;
  private readonly beats = new Set<Heartbeat>();

  constructor(private readonly opts: VirtualClockOptions) {
    this.t = opts.startMs;
  }

  now(): number { return this.t; }

  /** Heartbeats fired so far. */
  heartbeatsFired(): number { return this.fired; }

  /** How far the clock has moved since the start: the real waiting the replay did not do. */
  advancedMs(): number { return this.t - this.opts.startMs; }

  /** Register a heartbeat. Returns its canceller. */
  setHeartbeat(fn: () => void, everyMs: number): () => void {
    const beat = { fn, everyMs, nextAt: this.t + everyMs };
    this.beats.add(beat);
    return () => { this.beats.delete(beat); };
  }

  /** Move to `to`, firing each heartbeat due on the way at its own time, not all at the end.
   *  Never moves backwards. */
  async advanceTo(to: number): Promise<void> {
    if (to < this.t) return;
    for (;;) {
      const [next] = [...this.beats].filter((beat) => beat.nextAt <= to).sort((a, b) => a.nextAt - b.nextAt);
      if (!next) break;
      this.t = next.nextAt;
      next.nextAt += next.everyMs;
      this.fired++;
      try { next.fn(); } catch { /* the lane reports its own faults */ }
      await this.opts.drain();
    }
    this.t = to;
  }
}
