/**
 * The client: one transcribe call, its attempts, and what each failure leads to.
 *
 * Whatever goes wrong, the caller gets a TranscriptionError with a kind, never a bare error and never a silent
 * empty transcript.
 */

import { dropSilentSegments, readAnswer } from './answer.js';
import { encodeAudio } from './audio-body.js';
import { resolveConfig, type ResolvedConfig, type TranscribeOptions, type TranscriptionClientConfig } from './config.js';
import { toFault, type TranscriptionError } from './faults.js';
import { log } from './log.js';
import { sendRequest, writeRequest, type FormShape, type SttRequest } from './request.js';
import { SttGate, type SttPressure } from './stt-gate.js';
import type { TranscriptionResult } from './stt-v1.js';
import { sttRequestTimeoutMs } from './timeout.js';

/** A request ready to send, and the shape it was written in. */
interface Prepared { shape: FormShape; bodyBytes: number; timeoutMs: number; request: SttRequest }

export class TranscriptionClient {
  /** Audio bytes of the most recent request. */
  lastBodyBytes = 0;
  private readonly config: ResolvedConfig;
  private readonly gate: SttGate;
  private readonly maySend: () => boolean;
  /** What the service has been found to accept. A refusal changes it for this and all later requests. */
  private shape: FormShape;
  /** Numbers the requests, so a timeout line can name one without its audio or text. */
  private requestSeq = 0;

  constructor(config: TranscriptionClientConfig) {
    this.config = resolveConfig(config);
    this.maySend = config.maySend ?? (() => true);
    this.shape = {
      audioFormat: this.config.audioFormat, responseFormat: 'verbose_json',
      granularities: this.config.wordTimestamps ? 'plain' : 'none',
    };
    this.gate = config.gate ?? new SttGate({
      maxConcurrent: config.maxConcurrent, breakerThreshold: config.breakerThreshold,
      backoffBaseMs: config.overloadBackoffBaseMs, backoffMaxMs: config.overloadBackoffMaxMs,
    });
  }

  /** The back-pressure this client's requests pass through; one gate is shared by a whole bot. */
  pressure(): SttPressure { return this.gate; }

  /**
   * Transcribe one window of audio. `language` forces a language; `prompt` is the text just before the window.
   *
   * One window is one request: every attempt sends the same bytes under the same key, unless the service
   * refused how it was written.
   */
  async transcribe(audioData: Float32Array, language?: string, prompt?: string, opts: TranscribeOptions = {}): Promise<TranscriptionResult> {
    const audioSec = audioData.length / this.config.sampleRate;
    const quietVoiceOnly = opts.quietVoiceOnly === true;
    const requestId = ++this.requestSeq;
    const attempts = this.config.maxRetries + 1;
    let prepared: Prepared | undefined;

    for (let attempt = 1; attempt <= attempts;) {
      if (prepared?.shape !== this.shape) {
        prepared = this.prepare(audioData, audioSec, { language, prompt, task: opts.task });
      }
      this.lastBodyBytes = prepared.bodyBytes;
      let wasProbe = false;
      try {
        // Every request waits at the bot's shared gate: bounded in flight, held while the service is
        // overloaded, released in the order they came.
        const release = await this.gate.acquire();
        let result: TranscriptionResult;
        if (!this.maySend() || opts.wanted?.() === false) {
          if (release()) this.gate.onOtherFailure();   // a probe that was not sent tells nothing: the next may try
          return { text: '', language: language ?? 'unknown', duration: 0, segments: [] };
        }
        try {
          const data = await sendRequest(this.config, prepared.request, prepared.timeoutMs);
          result = readAnswer(data, { audioSec, language, confidenceFilter: this.config.confidenceFilter, quietVoiceOnly });
        } finally {
          wasProbe = release();
        }
        this.gate.onSuccess();
        return dropSilentSegments(result, audioData, this.config.sampleRate, this.config.keepQuietVoice && quietVoiceOnly);
      } catch (err) {
        const fault = toFault(err);
        if (fault.kind === 'timeout' && fault.status === undefined) {
          log(`[TranscriptionClient] [STT-TIMEOUT] request ${requestId} (${audioSec.toFixed(1)}s audio) `
            + `exceeded ${prepared.timeoutMs}ms on attempt ${attempt}/${attempts}`);
        }
        if (this.wroteItWrong(fault, prepared.shape)) {   // the next way of writing it is not a retry
          if (wasProbe) {
            this.gate.onSuccess();   // the service answers; only the form was wrong
            log(`[TranscriptionClient] [STT-PROBE] request ${requestId}, the probe, was refused only for its form; sending it in the next one`);
          }
          continue;
        }
        const delayMs = this.retryDelay(fault, attempt, attempts);
        if (delayMs !== undefined) await new Promise((resolve) => setTimeout(resolve, delayMs));
        attempt++;
      }
    }
    throw new Error('Transcription failed: exhausted retries');   // only with a negative maxRetries
  }

  private prepare(audio: Float32Array, audioSec: number, form: Parameters<typeof writeRequest>[3]): Prepared {
    const { config, shape } = this;
    const body = encodeAudio(audio, shape.audioFormat, config.sampleRate);
    return {
      shape, bodyBytes: body.length, request: writeRequest(config, shape, body, form),
      timeoutMs: sttRequestTimeoutMs(audioSec, {
        capMs: config.requestTimeoutMs, minMs: config.minRequestTimeoutMs, perAudioSec: config.timeoutPerAudioSec,
        bodyBytes: body.length, minUploadBytesPerSec: config.minUploadBytesPerSec,
      }),
    };
  }

  /**
   * The service refused how the request was written: change that for this and all later requests.
   *
   *   timestamp_granularities   the plain field, which our own service reads → the array of the OpenAI schema
   *                             → not asked for
   *   verbose_json              → json, without segments
   *   FLAC                      → WAV
   *
   * Requests that were refused together change it once.
   */
  private wroteItWrong({ kind, detail = '' }: TranscriptionError, sent: FormShape): boolean {
    if (kind !== 'bad_request') return false;
    if (sent.granularities !== 'none' && /timestamp_granularities/i.test(detail)) {
      if (this.shape.granularities !== sent.granularities) return true;
      const granularities = sent.granularities === 'plain' ? 'array' : 'none';
      this.shape = { ...this.shape, granularities };
      log(`[TranscriptionClient] backend rejected timestamp_granularities; ${
        granularities === 'array' ? 'sending it as an array' : 'leaving it out'} for this and later requests`);
      return true;
    }
    if (sent.responseFormat === 'verbose_json' && /verbose_json/i.test(detail)) {
      if (this.shape.responseFormat === 'json') return true;
      log('[TranscriptionClient] backend rejected verbose_json; falling back to json for this and later requests');
      this.shape = { ...this.shape, responseFormat: 'json' };
      return true;
    }
    if (sent.audioFormat === 'flac' && /flac|format|decode|unsupported|invalid (audio|file)/i.test(detail)) {
      log('[TranscriptionClient] backend rejected FLAC; sending WAV for this and later requests');
      if (this.shape.audioFormat === 'flac') this.shape = { ...this.shape, audioFormat: 'wav' };
      return true;
    }
    return false;
  }

  /**
   * How long this request waits before its next attempt. Throws the fault when it is not worth a retry or no
   * attempt is left.
   *
   *   overloaded   the service's state, not this request's: the gate pauses every request, so no wait here
   *   retryable    retryDelayMs, doubled per attempt
   */
  private retryDelay(fault: TranscriptionError, attempt: number, attempts: number): number | undefined {
    const isLast = attempt === attempts;
    if (fault.overloaded) {
      const pauseMs = this.gate.onOverload(fault.retryAfterMs);
      if (!isLast) {
        log(`[TranscriptionClient] [STT-OVERLOAD] ${fault.message} (attempt ${attempt}/${attempts}) — `
          + `all submissions paused ${pauseMs}ms${fault.retryAfterMs !== undefined ? ' (Retry-After)' : ''}`);
        return undefined;
      }
    } else {
      this.gate.onOtherFailure();
      if (fault.retryable && !isLast) {
        const delayMs = this.config.retryDelayMs * 2 ** (attempt - 1);
        log(`[TranscriptionClient] ${fault.kind} (attempt ${attempt}/${attempts}): ${fault.message}. Retrying in ${delayMs}ms...`);
        return delayMs;
      }
    }
    log(`[TranscriptionClient] transcription failed after ${attempt} attempt(s): ${fault.message}`);
    throw fault;
  }
}
