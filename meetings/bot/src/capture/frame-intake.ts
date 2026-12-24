/**
 * Captured frames from the page into the gate, and what passes the gate into the tape and the lane.
 * No page is needed to run it, so what a closed gate stops is proven offline.
 */
import type { Frame, RefusalGate } from '../refusal/gate.js';
import type { BotPipeline } from '../transcription/index.js';

export interface FrameIntakeDeps {
  gate: RefusalGate;
  pipeline: Pick<BotPipeline, 'feedAudio' | 'feedMixedAudio'>;
  /** One combined stream for the mixed lane, instead of one channel per speaker. */
  useMix: boolean;
  /** Loudness only, for "is anyone still here". It keeps no sound, so it reads every frame. */
  observe: (pcm: Float32Array) => void;
  /** The captured-signal tape. It takes a frame before the lane does. */
  tape: (channel: number, pcm: Float32Array, tsMs: number, name?: string) => void;
}

/** The two functions the page calls with a frame. PCM crosses as plain numbers and is restored here. */
export function createFrameIntake({ gate, pipeline, useMix, observe, tape }: FrameIntakeDeps) {
  // One gate may stand before two captures for a moment, when the bot moves to a second page. Each hands on what it
  // offered itself, so no frame reaches the tape or the lane twice.
  const own = new WeakSet<Frame>();
  const offTape = gate.onPass((frame) => { if (own.has(frame)) tape(frame.channel, frame.pcm, frame.tsMs, frame.name); });
  const offLane = gate.onPass((frame) => {
    if (!own.has(frame)) return;
    const { channel, pcm, tsMs, name } = frame;
    if (useMix) pipeline.feedMixedAudio(pcm, tsMs);
    else pipeline.feedAudio(channel, name, pcm, tsMs);
  });
  const take = (channel: number, name: string | undefined, samples: number[], tsMs = Date.now()): void => {
    const pcm = new Float32Array(samples);
    observe(pcm);
    const frame: Frame = { channel, name, nameSource: 'inferred', pcm, tsMs };
    own.add(frame);
    gate.offer(frame);
  };
  return {
    /** The capture ended: the tape and the lane read no more from it. */
    stop: (): void => { offTape(); offLane(); },
    /** A frame with no name. In the per-channel lane an unnamed track opens the turn unknown, and is named once
     *  the page has resolved it. */
    onPerSpeakerAudio: (channel: number, samples: number[], tsMs?: number): void => take(channel, undefined, samples, tsMs),
    /** A frame whose name the page stamped on it. */
    onNamedAudio: (channel: number, name: string | undefined, samples: number[], tsMs?: number): void => take(channel, name, samples, tsMs),
  };
}
