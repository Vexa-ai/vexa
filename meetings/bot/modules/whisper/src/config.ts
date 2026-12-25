/** The client's settings and one request's options, with their defaults. */

import type { AudioFormat } from './audio-body.js';
import type { ConfidenceFilterMode } from './confidence.js';
import type { SttGate } from './stt-gate.js';
import {
  DEFAULT_STT_MIN_REQUEST_TIMEOUT_MS, DEFAULT_STT_MIN_UPLOAD_BYTES_PER_SEC, DEFAULT_STT_REQUEST_TIMEOUT_MS,
  DEFAULT_STT_TIMEOUT_PER_AUDIO_SEC,
} from './timeout.js';
import type { Resolver } from './url-guard.js';

export interface TranscribeOptions {
  /** This audio is under the caller's level gates and was sent only because a voice was heard in it.
   *  Its answer counts only as segments that lie in the audio and carry a good score: text without
   *  segments, a segment without a start or an end, or one without a score is left out, and no
   *  segment ends past the end of the audio sent. */
  quietVoiceOnly?: boolean;
  /** Asked before every attempt: once it says no, this audio is not sent any more and the answer is empty. */
  wanted?: () => boolean;
  /** 'translate' asks for English whatever is spoken. Default: 'transcribe'. */
  task?: 'transcribe' | 'translate';
}

export interface TranscriptionClientConfig {
  /** The service's address: a bare base ("http://localhost:8083"), one that ends in /v1, or the full URL. */
  serviceUrl: string;
  /** Bearer token, when the service wants one. */
  apiToken?: string;
  /** Attempts after the first for a retryable failure. Default 3. */
  maxRetries?: number;
  /** First delay between retries (ms); it doubles each time. Default 1000. */
  retryDelayMs?: number;
  /** Ceiling of one request's timeout (ms). Default 90000. */
  requestTimeoutMs?: number;
  /** Floor of one request's timeout (ms). Default 30000. */
  minRequestTimeoutMs?: number;
  /** Seconds of timeout per second of audio. Default 3. */
  timeoutPerAudioSec?: number;
  /** The slowest uplink a request's upload is given time for (bytes/s). Default 16384. */
  minUploadBytesPerSec?: number;
  /** Upload encoding. A service that refuses the default, FLAC, is sent WAV from then on. */
  audioFormat?: AudioFormat;
  /** Sample rate of the audio passed in. Default 16000. */
  sampleRate?: number;
  /** Longest speech segment before the model must split (seconds). Unset: the service's default. */
  maxSpeechDurationSec?: number;
  /** Shortest silence that splits a segment (ms). Unset: the service's default. */
  minSilenceDurationMs?: number;
  /** The `model` form field. Services that check it need the name they serve. Default 'whisper-1'. */
  model?: string;
  /** Ask for word times, by which the mixed lane tells speakers apart. Default true; false for a service that
   *  refuses the field. */
  wordTimestamps?: boolean;
  /** The endpoint was chosen by a customer, not by this deployment: every request is held to the URL guard, and
   *  refused when the address names, or resolves to, an internal one. Default false: the deployment's own
   *  endpoint may live on a private network. */
  publicOnly?: boolean;
  /** Replaces DNS for the guard (tests). */
  resolveHost?: Resolver;
  /** The bot's shared gate: pass one to every client of a bot. Without it the client makes its own from the
   *  four options below. */
  gate?: SttGate;
  /** Asked right before each request leaves, also a retry or one that waited its turn. When it says no, the audio is
   *  not sent and the call answers with no speech. Default: always yes. */
  maySend?: () => boolean;
  /** Requests at the service at once. Default 8. */
  maxConcurrent?: number;
  /** Consecutive overload answers that open the breaker. Default 3. */
  breakerThreshold?: number;
  /** Pause on overload without a Retry-After: the first and the longest (ms). Default 2000 and 30000. */
  overloadBackoffBaseMs?: number;
  overloadBackoffMaxMs?: number;
  /** 'strict' also drops segments decoded with a low average log-probability (`confidence.ts`). Default 'off'. */
  confidenceFilter?: ConfidenceFilterMode;
  /** On a request marked `quietVoiceOnly`, keep text over audio quieter than a normal voice when that audio
   *  holds a voice (`voice.ts`) and the service gave the text a good score. Default false: any text over audio
   *  that quiet is dropped. */
  keepQuietVoice?: boolean;
  /** Names and domain words the model should prefer when it hears something close ("Robin", "review queue"),
   *  sent as `hotwords` with every request. A service that checks its fields may refuse it. */
  hotwords?: string;
  /** A fixed opening of every request's `prompt`: a sentence in the meeting's vocabulary and style. The
   *  request's own context follows it. */
  initialPrompt?: string;
}

/** The longest `hotwords` / `initialPrompt` sent (characters): the model reads a few hundred tokens of context
 *  at most, and the request's own context needs its share. */
export const STT_BIAS_MAX_CHARS = 600;

/** One line, bounded: a value from configuration can never add a form part or outgrow the context. */
export function sttBiasText(raw: string | undefined): string {
  return (raw ?? '').replace(/[\r\n]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, STT_BIAS_MAX_CHARS);
}

export type ResolvedConfig = ReturnType<typeof resolveConfig>;

/** The settings with their defaults filled in, and `serviceUrl` the full address of the endpoint. */
export function resolveConfig(config: TranscriptionClientConfig) {
  return {
    serviceUrl: endpointOf(config.serviceUrl),
    apiToken: config.apiToken,
    maxRetries: config.maxRetries ?? 3,
    retryDelayMs: config.retryDelayMs ?? 1000,
    requestTimeoutMs: config.requestTimeoutMs ?? DEFAULT_STT_REQUEST_TIMEOUT_MS,
    minRequestTimeoutMs: config.minRequestTimeoutMs ?? DEFAULT_STT_MIN_REQUEST_TIMEOUT_MS,
    timeoutPerAudioSec: config.timeoutPerAudioSec ?? DEFAULT_STT_TIMEOUT_PER_AUDIO_SEC,
    minUploadBytesPerSec: config.minUploadBytesPerSec ?? DEFAULT_STT_MIN_UPLOAD_BYTES_PER_SEC,
    audioFormat: config.audioFormat ?? 'flac',
    sampleRate: config.sampleRate ?? 16000,
    maxSpeechDurationSec: config.maxSpeechDurationSec,
    minSilenceDurationMs: config.minSilenceDurationMs,
    model: config.model ?? 'whisper-1',
    wordTimestamps: config.wordTimestamps ?? true,
    publicOnly: config.publicOnly ?? false,
    resolveHost: config.resolveHost,
    confidenceFilter: config.confidenceFilter ?? 'off',
    keepQuietVoice: config.keepQuietVoice ?? false,
    hotwords: sttBiasText(config.hotwords),
    initialPrompt: sttBiasText(config.initialPrompt),
  };
}

function endpointOf(serviceUrl: string): string {
  const base = serviceUrl.replace(/\/+$/, '');
  if (base.endsWith('/v1/audio/transcriptions')) return base;
  return `${base}${base.endsWith('/v1') ? '' : '/v1'}/audio/transcriptions`;
}
