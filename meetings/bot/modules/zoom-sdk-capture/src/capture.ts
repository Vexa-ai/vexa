/**
 * Native SDK audio frames become capture.v1 audio chunks: one stable channel per participant,
 * 16 kHz, stamped with the SDK's own time.
 *
 * A fault stops capture: the reason goes to `onError`, the port is unsubscribed and the sink is
 * finalized. Capture never goes on with a stream it cannot vouch for.
 */
import type { CaptureV1Sink } from '@vexa/capture-codec';
import { DELAY_SAMPLES, PcmDecimator } from './audio.js';
import type { SdkCaptureFault } from './faults.js';
import type { CaptureMode, SdkAudioFrame, SdkCaptureEvent, SdkCapturePort } from './port.js';

/** The one channel mixed audio goes out on. */
export const MIXED_CHANNEL = 999;
/** Participant channels are 1..998. */
export const MAX_PARTICIPANT_CHANNELS = 998;
/** No frame for this long (ms) is a fault: `no_audio` before the first frame, `audio_stalled` after. */
export const NO_AUDIO_MS = 15000;
/** A gap between frames longer than this (ms) is real silence: the channel's clock jumps to the new frame. */
export const GAP_MS = 100;
/** Samples per millisecond of the 16 kHz output. */
const OUTPUT_SAMPLES_PER_MS = 16;

export interface SdkCaptureOptions {
  /** Default 'per-participant'. Frames of the other mode are ignored. */
  mode?: CaptureMode;
  /** The SDK's capture states, and `receiving_audio` once the first real frame is out. */
  onState?: (state: string) => void;
  /** Why capture stopped: an SdkCaptureFault, or the native runtime's own code. */
  onError?: (code: string) => void;
  /** Default NO_AUDIO_MS. */
  noAudioMs?: number;
}

export interface SdkCapture {
  /** Subscribe to the port and ask the SDK to start. Once only; throws `capture_already_started` after that. */
  start(): Promise<void>;
  /** Unsubscribe, stop the SDK's capture and finalize the sink. Safe to call again; does not leave the meeting. */
  stop(): Promise<void>;
}

/** One participant's channel: its index, its own decimator, and the time of its next sample. */
interface Track { index: number; resampler: PcmDecimator; nextTs: number }

export function createSdkCapture(
  runtime: SdkCapturePort,
  sink: CaptureV1Sink,
  options: SdkCaptureOptions = {},
): SdkCapture {
  const mode = options.mode ?? 'per-participant';
  const tracks = new Map<number, Track>();
  let unsubscribe: (() => void) | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopping: Promise<void> | undefined;
  let started = false;
  let active = false;
  /** True once the first real frame is out. */
  let receiving = false;

  function fault(code: string): void {
    try { options.onError?.(code); } finally { void stop().catch(() => {}); }
  }

  /** Start the no-audio timer again; it fires `no_audio` or `audio_stalled`. */
  function watchdog(): void {
    clearTimeout(timer);
    timer = setTimeout(() => fault(receiving ? 'audio_stalled' : 'no_audio'), options.noAudioMs ?? NO_AUDIO_MS);
  }

  function onEvent(event: SdkCaptureEvent): void {
    if (!active) return;
    if (event.kind === 'capture-failure') { fault(event.code); return; }
    if (event.kind === 'capture-state') { options.onState?.(event.state); return; }
    if (event.mode !== mode || event.isSelf) return;
    try { onFrame(event); } catch (error) { fault((error as Error).message); }
  }

  /**
   * One frame → one chunk: find or open the participant's channel, keep a gap as silence, convert
   * to 16 kHz, send it, and advance the channel's clock by the samples sent.
   */
  function onFrame(frame: SdkAudioFrame): void {
    if (frame.channels !== 1 || !Number.isFinite(frame.ts) || !Number.isInteger(frame.userId)) {
      throw refusal('invalid_audio_frame');
    }
    const track = trackOf(frame);
    if (track.resampler.sampleRate !== frame.sampleRate) throw refusal('sample_rate_changed');
    const start = frameStart(frame);
    // Keep a real silence as a gap; never close it by joining two turns.
    if (start - track.nextTs > GAP_MS) {
      track.resampler = new PcmDecimator(frame.sampleRate);
      track.nextTs = start;
    }
    const samples = track.resampler.push(frame.pcm);
    if (!samples.length) return;
    sink.audioChunk({
      speakerId: `sdk-${frame.userId}`,
      speakerIndex: track.index,
      samples,
      ts: track.nextTs,
      ...(frame.speakerName ? { speakerName: frame.speakerName } : {}),
    });
    track.nextTs += samples.length / OUTPUT_SAMPLES_PER_MS;
    watchdog();
    if (!receiving) { receiving = true; options.onState?.('receiving_audio'); }
  }

  /** The participant's channel, opened at their first frame. */
  function trackOf(frame: SdkAudioFrame): Track {
    const known = tracks.get(frame.userId);
    if (known) return known;
    if (tracks.size >= MAX_PARTICIPANT_CHANNELS) throw refusal('too_many_tracks');
    const track: Track = {
      index: mode === 'mixed' ? MIXED_CHANNEL : tracks.size + 1,
      resampler: new PcmDecimator(frame.sampleRate),
      nextTs: frameStart(frame),
    };
    tracks.set(frame.userId, track);
    return track;
  }

  function stop(): Promise<void> {
    if (stopping) return stopping;
    active = false;
    clearTimeout(timer);
    unsubscribe?.();
    stopping = (async () => {
      try { if (started) await runtime.stopCapture(); } finally { await sink.finalize(); }
    })();
    return stopping;
  }

  async function start(): Promise<void> {
    if (started || stopping) throw refusal('capture_already_started');
    started = true;
    active = true;
    unsubscribe = runtime.subscribe(onEvent);
    try {
      await runtime.startCapture(mode);
      if (active) watchdog();
    } catch (error) {
      await stop();
      throw error;
    }
  }

  return { start, stop };
}

/** When a frame's first sample was heard: its end time, less its length, less the decimator's delay. */
function frameStart(frame: SdkAudioFrame): number {
  const samples = frame.pcm.byteLength / 2;
  return frame.ts - (samples / frame.sampleRate) * 1000 - (DELAY_SAMPLES * 1000) / frame.sampleRate;
}

function refusal(code: SdkCaptureFault): Error {
  return Error(code);
}
