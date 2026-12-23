/**
 * When a window goes to Whisper, and when it is closed instead.
 */
import type { WindowTuning } from './config.js';
import type { SpeakerWindow } from './speaker-window.js';

/** Why audio was handed to the caller. */
export type GmeetCompatibleSubmissionTrigger =
  /** The timer. */
  | 'interval'
  /** requestTranscription, the interval honored. */
  | 'manual'
  /** requestTranscription or a flush that bypasses the interval. */
  | 'forced'
  /** Timestamped input jumped; the audio before the jump is closed. */
  | 'input-gap'
  /** The turn closed while a request was in flight; the audio still held is sent again. */
  | 'deferred-final';

/** What a timer tick does with a window. */
export type IntervalVerdict =
  | 'nothing'
  | 'submit'
  /** No audio for a while: one last attempt, whose answer is final. */
  | 'submit-final'
  /** No audio for a while and the last attempt brought nothing: publish the last answer, start afresh. */
  | 'close-idle'
  /** Nothing confirmed for the longest length allowed: publish the last answer, start afresh. */
  | 'close-too-long';

export function dueOnInterval(window: SpeakerWindow, tuning: Required<WindowTuning>, sampleRate: number, nowMs: number): IntervalVerdict {
  if (window.inFlight) return 'nothing';
  const heldSec = window.totalSamples / sampleRate;
  if (nowMs - window.lastAudioTimestamp > tuning.idleTimeoutSec * 1000 && heldSec > 0) {
    return window.idleSubmitted ? 'close-idle' : 'submit-final';
  }
  if (heldSec > tuning.maxBufferDuration) return 'close-too-long';
  return heldSec >= tuning.minAudioDuration ? 'submit' : 'nothing';
}

/** Whether a requestTranscription that is not forced may submit now. */
export function dueOnRequest(window: SpeakerWindow, tuning: Required<WindowTuning>, sampleRate: number, nowMs: number): boolean {
  return nowMs >= window.nextManualSubmitAtMs && window.totalSamples / sampleRate >= tuning.minAudioDuration;
}

/** Root-mean-square energy of PCM in [-1, 1]; 0 for an empty array. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}
