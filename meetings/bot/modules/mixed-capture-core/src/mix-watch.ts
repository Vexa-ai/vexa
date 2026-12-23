/**
 * Whether the mixed-lane audio chain is running at all.
 *
 * The chain is two 16 kHz contexts: one combines the remote streams, the other reads the result
 * through a ScriptProcessor. Either may never start, or be suspended for good when the audio device
 * fails. No callback fires then, so no frame, no error and no log line says that the bot hears
 * nothing. Silence is not a fault here: a running chain calls back whether or not anyone speaks.
 */

/** A 16 kHz-style context. `deviceless` asks for one that renders on a timer, with no output device. */
export function newCaptureContext(sampleRate: number, deviceless = false): AudioContext {
  if (deviceless) {
    try { return new AudioContext({ sampleRate, sinkId: { type: 'none' } } as AudioContextOptions); }
    catch { /* unsupported: use the default device */ }
  }
  return new AudioContext({ sampleRate });
}

/** The part of a MixedAudioCapture the watch reads. */
export interface WatchedCapture {
  /** Time since the capture last received a buffer, silent ones included. */
  idleMs(): number;
  /** State of the capture's own AudioContext. */
  state(): string;
}

export interface MixWatchVerdict {
  verdict: 'running' | 'waiting' | 'stalled';
  /** Which half stands still, when one does. */
  reason?: 'mix_context' | 'capture';
  mixState: string;
  captureState?: string;
  /** How long it has stood still. */
  stalledMs: number;
}

export interface MixWatch {
  /** Call periodically. `capture` is null while there is none yet. */
  check(ctx: AudioContext, capture: WatchedCapture | null): MixWatchVerdict;
  /** The chain was replaced; the next one gets longer to start, until one runs. */
  rebuilt(): void;
  /** Replacements since the chain last ran. */
  readonly rebuilds: number;
}

export interface MixWatchOptions {
  /** Standing still this long is a stall. Default 4000. */
  stallMs?: number;
  /** Longest wait between two replacements. Default 30000. */
  maxWaitMs?: number;
  now?: () => number;
}

export function createMixWatch(opts: MixWatchOptions = {}): MixWatch {
  const stallMs = opts.stallMs ?? 4000;
  const maxWaitMs = opts.maxWaitMs ?? 30_000;
  const now = opts.now ?? (() => performance.now());
  let watched: AudioContext | null = null;
  let clock = 0;
  let movedAt = 0;
  let suspicions = 0;
  let rebuilds = 0;

  return {
    get rebuilds() { return rebuilds; },
    rebuilt() { rebuilds++; suspicions = 0; },
    check(ctx, capture) {
      const t = now();
      if (ctx !== watched) { watched = ctx; clock = 0; movedAt = t; }
      if (ctx.currentTime > clock) { clock = ctx.currentTime; movedAt = t; }
      const mixIdle = t - movedAt;
      const captureIdle = capture ? capture.idleMs() : 0;
      const at = { mixState: ctx.state, captureState: capture?.state(), stalledMs: Math.round(Math.max(mixIdle, captureIdle)) };

      const limit = Math.min(stallMs * 2 ** rebuilds, maxWaitMs);
      if (mixIdle > limit || captureIdle > limit) {
        // A page whose main thread was blocked shows the same gap once; a dead chain shows it again.
        const reason = mixIdle > limit ? 'mix_context' as const : 'capture' as const;
        return { verdict: ++suspicions >= 2 ? 'stalled' : 'waiting', reason, ...at };
      }
      suspicions = 0;
      if (!capture || clock === 0 || at.stalledMs >= stallMs / 2) return { verdict: 'waiting', ...at };
      rebuilds = 0;
      return { verdict: 'running', ...at };
    },
  };
}
