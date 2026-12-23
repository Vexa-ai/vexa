/**
 * Which turn source the lane listens to: the segmentation model, the transport, or the model until the
 * transport speaks.
 *
 * Both sources see every frame, so the one not listened to is warm when it is needed. Only the authoritative
 * one's edges reach the lane, and each change of authority is one observation.
 *
 * A transport that has said nothing yet opens no turns, which would be a hole in the transcript. So in 'auto'
 * the model carries the meeting from the first frame.
 */

import { env as transformersEnv } from '@huggingface/transformers';
import {
  CsrcTurnSource, PyannoteSegmenter, PyannoteTurnSource,
  type TransportEvent, type TurnClosedEvent, type TurnGrownEvent, type TurnOpenedEvent, type TurnSourceCallbacks,
} from '../turns/index.js';
import type { AudioRing } from './audio-ring.js';
import type { ChunkedTranscriberCallbacks, TurnSourceObservation } from './callbacks.js';
import type { LaneSettings } from './settings.js';

export type Spine = 'pyannote' | 'csrc';

export interface SpineSink {
  turnOpened(ev: TurnOpenedEvent): void;
  turnGrown(ev: TurnGrownEvent): void;
  turnClosed(ev: TurnClosedEvent): void;
  /** Authority moved: close the open turn at `tMs`, and open the next there when `reopen`. Returns the instant
   *  used, which is never later than the newest audio. */
  spineMoved(tMs: number, reopen: boolean): number;
}

/**
 *   mode      starts on  moves to csrc when          moves back when
 *   pyannote  pyannote   never                       -
 *   csrc      csrc       -                           the transport is silent while people speak
 *   auto      pyannote   first transport transition  the transport is silent while people speak
 *
 * In 'auto', no transition within the grace, or one move back, disarms the transport for the session.
 */
export class SpineSwitch {
  private authoritative: Spine = 'pyannote';
  private disarmed = false;
  private model: PyannoteTurnSource | null = null;
  private csrc: CsrcTurnSource | null = null;
  private readonly mode: 'pyannote' | 'csrc' | 'auto';
  private readonly graceMs: number;

  constructor(
    private readonly cb: ChunkedTranscriberCallbacks,
    private readonly settings: LaneSettings,
    private readonly ring: AudioRing,
    private readonly sink: SpineSink,
    private readonly log: (msg: string) => void,
  ) {
    this.mode = cb.turnSource ?? 'pyannote';
    this.graceMs = cb.turnSourceGraceMs ?? settings.turnSourceGraceMs;
  }

  /** Load the cut source and, unless the mode is 'pyannote', stand the transport beside it. */
  async load(): Promise<void> {
    transformersEnv.allowLocalModels = true;
    transformersEnv.allowRemoteModels = true;   // without the image's cache, the first run downloads the model
    if (this.settings.modelCacheDir) transformersEnv.cacheDir = this.settings.modelCacheDir;
    const makeSegmenter = this.cb.makeSegmenter
      ?? ((onBoundary) => PyannoteSegmenter.create({ inferIntervalMs: 500, onBoundary }));
    this.model = await PyannoteTurnSource.create(this.edgesOf('pyannote'), makeSegmenter, this.log);
    if (this.mode === 'pyannote') return;
    this.csrc = new CsrcTurnSource(this.edgesOf('csrc'), {
      onDead: ({ reason, tMs, quietMs }) => this.demoteTransport(reason, tMs, { quiet_ms: quietMs }),
      log: (msg) => this.log(`csrc: ${msg}`),
    });
    if (this.mode === 'csrc') this.authoritative = 'csrc';
  }

  get current(): Spine { return this.authoritative; }

  /** The transport while its edges are listened to, else null. */
  get transport(): CsrcTurnSource | null { return this.authoritative === 'csrc' ? this.csrc : null; }

  onAudio(pcm: Float32Array, tsMs: number): void {
    this.model?.onAudio(pcm, tsMs);
    this.csrc?.onAudio(pcm, tsMs);
  }

  /** One transport transition. Authority moves before the event is delivered: the source opens its first turn
   *  from inside that call, and a turn opened before the move would be dropped. */
  onTransportEvent(ev: TransportEvent): void {
    if (!this.csrc) return;
    if (!this.csrc.armed) this.promoteTransport(ev.tMs);
    this.csrc.onTransportEvent(ev);
  }

  /** 'auto': give up on a transport that said nothing within the grace. */
  checkGrace(): void {
    if (this.mode !== 'auto' || this.disarmed || !this.csrc || this.csrc.armed || this.authoritative === 'csrc') return;
    const { firstAudioMs, latestAudioMs } = this.ring;
    if (firstAudioMs === null || latestAudioMs - firstAudioMs < this.graceMs) return;
    this.disarmed = true;
    this.log(`no transport transition within ${this.graceMs}ms — staying on the pyannote spine`);
    this.observe({
      type: 'turn-source-fallback', from: 'pyannote', to: 'pyannote',
      reason: 'no-transport-signal', tMs: latestAudioMs, detail: { grace_ms: this.graceMs },
    });
  }

  /** Resolves once neither source has work in flight. */
  async settled(): Promise<void> {
    await this.model?.settled();
    await this.csrc?.settled();
  }

  /** Reset the cut source at session end. */
  reset(): void { this.model?.reset(); }

  health(): Record<string, unknown> {
    return { pyannote: this.model?.health(), ...(this.csrc ? { csrc: this.csrc.health() } : {}) };
  }

  /** The callbacks one source is given: its edges pass only while it is authoritative. */
  private edgesOf(spine: Spine): TurnSourceCallbacks {
    const pass = <E>(to: (ev: E) => void) => (ev: E): void => { if (this.authoritative === spine) to(ev); };
    return {
      turnOpened: pass((ev) => this.sink.turnOpened(ev)),
      turnGrown: pass((ev) => this.sink.turnGrown(ev)),
      turnClosed: pass((ev) => this.sink.turnClosed(ev)),
    };
  }

  private promoteTransport(tMs: number): void {
    if (this.mode !== 'auto' || this.disarmed || this.authoritative === 'csrc') return;
    this.authoritative = 'csrc';
    this.sink.spineMoved(tMs, false);
    this.log(`turn spine → csrc (transport armed at ${tMs})`);
    this.observe({ type: 'turn-source-armed', from: 'pyannote', to: 'csrc', reason: 'transport-armed', tMs });
  }

  /** The next turn opens at once: the model may not report a boundary for a while, and people are speaking. */
  private demoteTransport(reason: 'transport-silent', tMs: number, detail: Record<string, unknown>): void {
    if (this.authoritative !== 'csrc') return;
    this.authoritative = 'pyannote';
    this.disarmed = true;
    const at = this.sink.spineMoved(tMs, true);
    this.log(`turn spine → pyannote (${reason})`);
    this.observe({ type: 'turn-source-fallback', from: 'csrc', to: 'pyannote', reason, tMs: at, detail });
  }

  private observe(o: TurnSourceObservation): void { this.cb.onObservation?.(o); }
}
