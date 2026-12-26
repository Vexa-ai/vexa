/**
 * The transport as a turn source: a turn opens when a source becomes audible and closes when it stops. These
 * edges are observed, not inferred, and each carries a track id that is stable for the whole meeting.
 *
 * One turn is open at a time, because the audio is one mix. The state is the set of audible sources:
 *
 *   {}         nothing open: silence is never sent to speech-to-text
 *   {a}        a turn with trackId = a
 *   {a, b, …}  a contested turn: its own span, no trackId
 *
 * Every change between these three shapes cuts. A change of membership inside the contested shape does not: it
 * would shred crosstalk into slivers that nobody could be named for anyway.
 */

import type {
  TransportEvent, TurnCloseReason, TurnSource, TurnSourceCallbacks, TurnSourceHealth,
} from './turn-source.js';

const envNumber = (name: string, fallback: number): number => {
  const raw = typeof process !== 'undefined' ? process.env?.[name] : undefined;
  const n = raw !== undefined && raw !== '' ? Number(raw) : NaN;
  return Number.isFinite(n) && n > 0 ? n : fallback;
};

/** How long a source may stay quiet before its turn closes: a breath, or a gap in its packets. Too small
 *  shatters a sentence; too large merges two speakers. The capture side has waited 800 ms before it reports
 *  a stop, so a close comes up to about 1.4 s late. */
export const CSRC_HYSTERESIS_MS = envNumber('VEXA_CSRC_HYSTERESIS_MS', 600);
/** This much audible audio without one transition means the transport stopped reporting while the meeting went
 *  on. A silent room never trips it. */
export const CSRC_DEATH_MS = envNumber('VEXA_CSRC_DEATH_MS', 45_000);
/** Below this level a frame is no evidence that anyone speaks. */
const DEATH_RMS = 0.006;
/** Closed spans remembered for `ownerAt`. */
const MAX_HISTORY = 4000;

export interface CsrcTurnSourceOptions {
  hysteresisMs?: number;
  /** Fired once when the transport goes silent under continuing speech. The host decides what takes over. */
  onDead?: (info: { reason: 'transport-silent'; tMs: number; quietMs: number }) => void;
  log?: (msg: string) => void;
}

interface OpenTurn { t0: number; trackId?: string; contested: boolean; tracks: Set<string> }

export class CsrcTurnSource implements TurnSource {
  readonly kind = 'csrc' as const;
  private readonly hysteresisMs: number;
  /** The audible sources. */
  private readonly active = new Set<number>();
  /** Sources that stopped, and when; each stays audible until the hysteresis has passed. */
  private readonly stopping = new Map<number, number>();
  private open: OpenTurn | null = null;
  /** The newest instant seen, in audio or in a transition. */
  private clock = 0;
  private audibleSinceTransitionMs = 0;
  private dead = false;
  private readonly history: { track: string; t0: number; t1: number }[] = [];
  private edges = 0;
  private transitions = 0;
  private contestedTurns = 0;
  private readonly seen = new Set<number>();

  constructor(private readonly cb: TurnSourceCallbacks, private readonly opts: CsrcTurnSourceOptions = {}) {
    this.hysteresisMs = opts.hysteresisMs ?? CSRC_HYSTERESIS_MS;
  }

  /** True once the transport has said anything. Until then this source opens no turns, and must not be the one
   *  the lane listens to. */
  get armed(): boolean { return this.transitions > 0; }

  onTransportEvent({ csrc, active, tMs }: TransportEvent): void {
    if (!Number.isFinite(csrc) || !Number.isFinite(tMs)) return;
    this.transitions++;
    this.seen.add(csrc);
    this.settle(tMs);   // what expired before this edge closes first, so turns close in time order
    this.audibleSinceTransitionMs = 0;
    if (!active) {
      if (this.active.has(csrc)) this.stopping.set(csrc, tMs);
      return;
    }
    this.stopping.delete(csrc);   // back within the hysteresis: the same turn goes on
    // The hysteresis bridges one speaker's own gaps. When somebody else starts, whoever was trailing off has
    // finished: end them where they stopped, or every clean hand-over would count as two people at once.
    for (const [other, stoppedAt] of [...this.stopping]) this.drop(other, Math.min(stoppedAt, tMs));
    if (this.active.has(csrc)) return;
    this.active.add(csrc);
    this.reconcile(tMs);
  }

  onAudio(pcm: Float32Array, tsMs: number): void {
    const durationMs = (pcm.length / 16000) * 1000;
    const endMs = tsMs + durationMs;
    this.settle(endMs);
    if (!this.dead && rms(pcm) >= DEATH_RMS) this.checkAlive(durationMs, endMs);
    if (!this.open) return;
    // A source that stopped owns audio only up to where it stopped.
    const edge = Math.min(endMs, ...this.stopping.values());
    if (edge > this.open.t0) this.cb.turnGrown?.({ tMs: edge, trackId: this.open.trackId });
  }

  /** Who was audible at one instant. Words have their own times, so each can be asked for separately. */
  ownerAt(tMs: number): { trackId?: string; contested: boolean } {
    const audible = this.audibleAt(tMs);
    return audible.length === 1 ? { trackId: audible[0], contested: false } : { contested: audible.length > 1 };
  }

  /** Every track audible at one instant. */
  tracksAudibleAt(tMs: number): string[] { return [...new Set(this.audibleAt(tMs))]; }

  /** End every source that has stopped, then close whatever is still open at `tMs`. */
  flush(tMs: number): void {
    const at = Math.max(tMs, this.clock);
    for (const [csrc, stoppedAt] of [...this.stopping]) this.drop(csrc, stoppedAt);
    this.active.clear();
    this.close(at, 'dispose');
  }

  /** Nothing is ever in flight: every edge comes from an event that has happened. */
  async settled(): Promise<void> {}

  reset(): void {
    this.active.clear();
    this.stopping.clear();
    this.open = null;
    this.audibleSinceTransitionMs = 0;
    this.dead = false;
  }

  health(): TurnSourceHealth {
    return {
      kind: this.kind, edges: this.edges, transitions: this.transitions,
      contested: this.contestedTurns, tracks: this.seen.size,
    };
  }

  private checkAlive(durationMs: number, tMs: number): void {
    this.audibleSinceTransitionMs += durationMs;
    if (this.audibleSinceTransitionMs < CSRC_DEATH_MS) return;
    this.dead = true;
    const quietMs = Math.round(this.audibleSinceTransitionMs);
    this.opts.log?.(`transport silent for ${quietMs}ms of energetic audio`);
    this.opts.onDead?.({ reason: 'transport-silent', tMs, quietMs });
  }

  private audibleAt(tMs: number): string[] {
    const audible = this.history.filter((span) => span.t0 <= tMs && tMs < span.t1).map((span) => span.track);
    if (this.open && this.open.t0 <= tMs) {
      for (const track of [...this.active].map(String)) if (!audible.includes(track)) audible.push(track);
    }
    return audible;
  }

  /** End the sources whose hysteresis has passed, in the order they stopped, each where it stopped. */
  private settle(nowMs: number): void {
    this.clock = Math.max(this.clock, nowMs);
    const due = [...this.stopping].filter(([, stoppedAt]) => stoppedAt + this.hysteresisMs <= nowMs);
    for (const [csrc, stoppedAt] of due.sort((a, b) => a[1] - b[1])) this.drop(csrc, stoppedAt);
  }

  private drop(csrc: number, atMs: number): void {
    this.stopping.delete(csrc);
    this.active.delete(csrc);
    this.reconcile(atMs);
  }

  /** Cut at `atMs` when the shape of the audible set is no longer the open turn's. */
  private reconcile(atMs: number): void {
    const tracks = [...this.active].map(String);
    const contested = tracks.length > 1;
    const trackId = contested ? undefined : tracks[0];
    if (this.open) {
      if (tracks.length > 0 && this.open.contested === contested && this.open.trackId === trackId) {
        for (const track of tracks) this.open.tracks.add(track);
        return;
      }
      this.close(atMs, this.open.contested || contested ? 'contest-edge'
        : tracks.length === 0 ? 'transport-inactive' : 'speaker-change');
    }
    if (tracks.length === 0) return;
    this.open = { t0: atMs, trackId, contested, tracks: new Set(tracks) };
    if (contested) this.contestedTurns++;
    this.edges++;
    this.cb.turnOpened({ t0: atMs, ...(trackId ? { trackId } : {}), ...(contested ? { contested } : {}) });
  }

  private close(atMs: number, reason: TurnCloseReason): void {
    if (!this.open) return;
    const { t0, trackId, contested, tracks } = this.open;
    const t1 = Math.max(atMs, t0);
    for (const track of tracks) this.history.push({ track, t0, t1 });
    if (this.history.length > MAX_HISTORY) this.history.splice(0, this.history.length - MAX_HISTORY);
    this.open = null;
    this.edges++;
    this.cb.turnClosed({
      t0, t1, reason, ...(trackId ? { trackId } : {}), ...(contested ? { contested } : {}), tracks: [...tracks],
    });
  }
}

function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
