/**
 * The buffer: one window of audio per speaker, submitted to Whisper again and again until its text settles.
 *
 * It holds audio and decides; it never calls Whisper and never publishes. The caller sets the three
 * callbacks and hands each Whisper answer back through handleTranscriptionResult. Its behaviour is the
 * Google Meet transcription window's; the parity test in the Google Meet pipeline holds the two together.
 */
import { tuningOf, type GmeetCompatibleBufferConfig, type ResolvedConfig, type WindowTuning } from './config.js';
import {
  dropConfirmedAudio, fullReset, newSpeakerWindow, trimTailAfter, windowAudio, windowEndMs,
  type SpeakerWindow, type WhisperSegment,
} from './speaker-window.js';
import { dueOnInterval, dueOnRequest, rms, type GmeetCompatibleSubmissionTrigger } from './submit.js';
import { judgeAnswer, wordsOf } from './confirm.js';
import { finalizeDraft, publishConfirmed, publishDraft, publishSpan, type Publisher } from './drafts.js';

/** The jump in timestamped input that closes a window (ms). */
const INPUT_GAP_MS = 2000;

/** How a log line names a speaker: by the length of the name, never the name itself. */
const speakerInLog = (name: string): string => `speaker (${name.length}-character name)`;

export class GmeetCompatibleBuffer {
  /** Called when a speaker's audio should be transcribed. */
  onSegmentReady: ((
    speakerId: string,
    speakerName: string,
    audioBuffer: Float32Array,
    trigger?: GmeetCompatibleSubmissionTrigger,
  ) => void) | null = null;

  /** Called when text is confirmed and should be published. */
  onSegmentConfirmed: Publisher['confirmed'] = null;

  /** Called with the text still forming. An empty string clears the speaker's draft. */
  onSegmentPending: Publisher['pending'] = null;

  private readonly config: ResolvedConfig;
  private readonly windows = new Map<string, SpeakerWindow>();
  /** One submission timer per speaker, with the interval it runs at. */
  private readonly timers = new Map<string, { timer: ReturnType<typeof setInterval>; ms: number }>();
  /** The window generation each speaker's last submission was sent under. */
  private readonly submittedGeneration = new Map<string, number>();
  /** The language last heard from anyone: what a window starts with until its own is known. */
  private heardLanguage: string | undefined;

  constructor(config: GmeetCompatibleBufferConfig = {}) {
    this.config = resolveConfig(config);
  }

  // ── Speakers ────────────────────────────────────────────────────────────────

  /** Open a window for a speaker and start its submission timer. A second call does nothing. */
  addSpeaker(speakerId: string, speakerName: string): void {
    if (this.windows.has(speakerId)) return;
    const window = newSpeakerWindow(speakerId, speakerName, this.config.now());
    this.windows.set(speakerId, window);
    window.nextManualSubmitAtMs += this.tuningOf(window).submitInterval * 1000;
    this.armTimer(window);
    this.config.log(`[SpeakerStreams] Added ${speakerInLog(speakerName)}`);
  }

  /** Publish what the speaker has as final, stop the timer and drop the window. */
  removeSpeaker(speakerId: string): void {
    clearInterval(this.timers.get(speakerId)?.timer);
    this.timers.delete(speakerId);
    const window = this.windows.get(speakerId);
    if (window) {
      const out = this.publisher();
      if (window.totalSamples > 0) publishConfirmed(window, window.lastTranscript, out);
      finalizeDraft(window, out);
    }
    this.windows.delete(speakerId);
  }

  removeAll(): void {
    for (const speakerId of this.getActiveSpeakers()) this.removeSpeaker(speakerId);
  }

  hasSpeaker(speakerId: string): boolean {
    return this.windows.has(speakerId);
  }

  /** Rename a speaker; true when the name changed. */
  updateSpeakerName(speakerId: string, newName: string): boolean {
    const window = this.windows.get(speakerId);
    if (!window || window.speakerName === newName) return false;
    this.config.log(`[SpeakerStreams] Updated speaker name: ${window.speakerName.length} → ${newName.length} characters`);
    window.speakerName = newName;
    return true;
  }

  getSpeakerName(speakerId: string): string | undefined {
    return this.windows.get(speakerId)?.speakerName;
  }

  getActiveSpeakers(): string[] {
    return Array.from(this.windows.keys());
  }

  // ── Audio in ────────────────────────────────────────────────────────────────

  /**
   * Add audio to a speaker's window.
   *
   * `atMs` is when the audio was spoken; a caller that delivers a turn late and all at once passes it,
   * so that published times are speech times. When it jumps, the audio before the jump is closed first:
   * two separate turns on one gapless timeline would get each other's times.
   */
  feedAudio(speakerId: string, audioData: Float32Array, atMs?: number): void {
    const window = this.windows.get(speakerId);
    if (!window) return;

    if (this.config.flushOnInputGap && atMs !== undefined && window.totalSamples > 0
        && atMs - windowEndMs(window, this.config.sampleRate) > INPUT_GAP_MS) {
      this.closeBeforeGap(window);
    }
    if (window.totalSamples === 0) window.windowStartMs = atMs ?? this.config.now();

    window.chunks.push(audioData);
    window.totalSamples += audioData.length;
    window.lastAudioTimestamp = this.config.now();
    window.idleSubmitted = false;
  }

  // ── Whisper answers in ──────────────────────────────────────────────────────

  /**
   * Take Whisper's answer for the audio last handed out.
   *
   * @param segmentEndSec end of the last segment, in seconds from the start of the submitted audio
   * @param segments      with them, leading segments confirm one by one as soon as they are stable;
   *                      without, only the whole text confirms
   * @returns false when the answer was discarded: the window was reset or closed while the request was
   *          in flight, or the text was empty or invented. The caller must not publish a draft for it.
   */
  handleTranscriptionResult(speakerId: string, transcript: string, segmentEndSec?: number, segments?: WhisperSegment[], language?: string): boolean {
    const window = this.windows.get(speakerId);
    if (!window) return false;
    window.inFlight = false;

    const submittedUnder = this.submittedGeneration.get(speakerId);
    if (submittedUnder !== undefined && submittedUnder < window.generation) return false;

    // Set before anything is published, so that what this answer confirms carries its language.
    if (language) {
      window.lastLanguage = this.heardLanguage = language;
      this.armTimer(window);
    }
    if (window.pendingFinal) {
      this.submitAfterClose(window);
      return false;
    }

    const text = transcript?.trim();
    const answerSegments = segments ?? [];
    const { isHallucination } = this.config;
    const out = this.publisher();
    const verdict = judgeAnswer(window, text, answerSegments, this.tuningOf(window).confirmThreshold, isHallucination);
    switch (verdict.is) {
      case 'rejected':
        if (verdict.invented) this.config.log(`[SpeakerStreams] [FILTERED] Hallucination for ${speakerInLog(window.speakerName)}: ${text.length} characters`);
        // The last attempt brought nothing, but the reader has already seen the answer before it.
        if (window.idleSubmitted) this.closeWith(window, window.lastTranscript);
        return false;

      case 'final':
        this.closeWith(window, text);
        return true;

      case 'prefix-confirmed':
        this.confirmPrefix(window, verdict.confirmed);
        if (this.config.publishTrailingDraftAfterPrefix && verdict.tail) publishDraft(window, verdict.tail, out);
        return true;

      case 'whole-text-confirmed':
        publishConfirmed(window, text, out);
        this.advance(window, segmentEndSec);
        return true;

      case 'draft':
        window.lastTranscript = text;
        window.confirmCount = verdict.confirmCount;
        if (answerSegments.length > 0) window.lastWords = wordsOf(answerSegments);
        // The draft is always the whole text still forming, so that it only grows on screen.
        publishDraft(window, text, out);
        return true;
    }
  }

  // ── Closing a window ────────────────────────────────────────────────────────

  /**
   * Close a speaker's turn: publish the last answer as final or, when there is none yet, submit the
   * audio one last time and publish that answer.
   *
   * @param force    kept for callers; a turn is flushed whatever its length
   * @param trimAtMs end of the turn; the audio after it belongs to the next window and is dropped here
   */
  async flushSpeaker(speakerId: string, force: boolean = false, trimAtMs?: number): Promise<void> {
    const window = this.windows.get(speakerId);
    if (!window) return;

    if (trimAtMs !== undefined) this.trimTail(window, trimAtMs);
    if (window.totalSamples === 0) {
      finalizeDraft(window, this.publisher());
      fullReset(window, this.config.now());
      return;
    }
    if (window.lastTranscript) {
      this.closeWith(window, window.lastTranscript);
      return;
    }
    const held = `${this.seconds(window)}s audio`;
    if (window.inFlight) {
      window.pendingFinal = true;
      this.config.log(`[SpeakerStreams] Close while in-flight for ${speakerInLog(window.speakerName)} — finalize deferred to response (${held} held)`);
      return;
    }
    window.idleSubmitted = true;
    this.config.log(`[SpeakerStreams] Flush-submit for ${speakerInLog(window.speakerName)} (${held}, no transcript yet)`);
    await this.submit(window, 'forced');
  }

  /**
   * Submit now instead of waiting for the timer: for replay, where no timer runs. Unless forced it keeps
   * the timer's interval and minimum of audio. True when audio was handed out.
   */
  async requestTranscription(speakerId: string, force: boolean = false): Promise<boolean> {
    const window = this.windows.get(speakerId);
    if (!window || window.inFlight) return false;
    if (!force && !dueOnRequest(window, this.tuningOf(window), this.config.sampleRate, this.config.now())) return false;
    const requested = await this.submit(window, force ? 'forced' : 'manual');
    if (requested) window.nextManualSubmitAtMs = this.config.now() + this.tuningOf(window).submitInterval * 1000;
    return requested;
  }

  // ── What a caller may read ──────────────────────────────────────────────────

  /** The id the speaker's next confirmed segment gets. */
  getSegmentId(speakerId: string): string {
    return `${speakerId}:${this.windows.get(speakerId)?.sequenceNumber ?? 0}`;
  }

  /** When the speaker's current window started (ms). */
  getBufferStartMs(speakerId: string): number {
    return this.windows.get(speakerId)?.windowStartMs ?? this.config.now();
  }

  /** The speaker's last confirmed text: the prompt for the next Whisper call. */
  getLastConfirmedText(speakerId: string): string {
    return this.windows.get(speakerId)?.lastConfirmedText ?? '';
  }

  // ── Inside ──────────────────────────────────────────────────────────────────

  private publisher(): Publisher {
    const { isHallucination, sampleRate, now, log } = this.config;
    return { confirmed: this.onSegmentConfirmed, pending: this.onSegmentPending, isHallucination, sampleRate, now, log };
  }

  private tuningOf(window: SpeakerWindow): Required<WindowTuning> {
    return tuningOf(this.config, window.lastLanguage, this.heardLanguage);
  }

  private seconds(window: SpeakerWindow): string {
    return (window.totalSamples / this.config.sampleRate).toFixed(1);
  }

  /** (Re)start a speaker's timer when its language's interval is not the one it runs at. */
  private armTimer(window: SpeakerWindow): void {
    if (!this.config.scheduleSubmissions) return;
    const { speakerId } = window;
    const ms = this.tuningOf(window).submitInterval * 1000;
    const running = this.timers.get(speakerId);
    if (running?.ms === ms) return;
    clearInterval(running?.timer);
    this.timers.set(speakerId, { timer: setInterval(() => this.trySubmit(speakerId), ms), ms });
  }

  /** The timer's tick. */
  private async trySubmit(speakerId: string): Promise<void> {
    const window = this.windows.get(speakerId);
    if (!window) return;
    const tuning = this.tuningOf(window);
    const nowMs = this.config.now();
    const idleSec = ((nowMs - window.lastAudioTimestamp) / 1000).toFixed(1);
    switch (dueOnInterval(window, tuning, this.config.sampleRate, nowMs)) {
      case 'submit':
        await this.submit(window, 'interval');
        return;
      case 'submit-final':
        window.idleSubmitted = true;
        this.config.log(`[SpeakerStreams] Idle submit for ${speakerInLog(window.speakerName)} (${idleSec}s idle, final submission)`);
        await this.submit(window, 'interval');
        return;
      case 'close-idle':
        this.config.log(`[SpeakerStreams] Idle cleanup for ${speakerInLog(window.speakerName)} (${idleSec}s idle)`);
        this.closeWith(window, window.lastTranscript);
        return;
      case 'close-too-long':
        if (window.lastTranscript) {
          this.config.log(`[SpeakerStreams] Hard cap force-flush for ${speakerInLog(window.speakerName)} (${this.seconds(window)}s > ${tuning.maxBufferDuration}s, no confirmation)`);
        }
        this.closeWith(window, window.lastTranscript);
    }
  }

  /** Hand the window's audio to the caller, unless there is none or it is silent. True when handed out. */
  private async submit(window: SpeakerWindow, trigger: GmeetCompatibleSubmissionTrigger): Promise<boolean> {
    if (window.totalSamples === 0 || !this.onSegmentReady) return false;
    const audio = windowAudio(window);
    // The window stays as it is: louder audio added later sends it, or the idle timeout closes it.
    if (rms(audio) < this.config.silenceRmsThreshold) {
      this.config.log(`[SpeakerStreams] [SILENT-SKIP] ${speakerInLog(window.speakerName)} ${this.seconds(window)}s window ` +
          `below RMS ${this.config.silenceRmsThreshold} — not submitting (no hallucination surface)`);
      return false;
    }

    window.inFlight = true;
    this.submittedGeneration.set(window.speakerId, window.generation);
    try {
      // The answer may come back before this returns (a cached one in replay), so the result is that
      // audio was handed out, not that a request is still in flight.
      this.onSegmentReady(window.speakerId, window.speakerName, audio, trigger);
      return true;
    } catch (err: any) {
      window.inFlight = false;
      this.config.log(`[SpeakerStreams] [STT-FAULT] ${err?.kind ?? 'error'} submitting for ` +
          `${speakerInLog(window.speakerName)}: ${String(err?.message ?? err)}`);
      return false;
    }
  }

  /** The turn closed while the request just answered was in flight: submit the audio still held. */
  private submitAfterClose(window: SpeakerWindow): void {
    window.pendingFinal = false;
    if (window.totalSamples === 0) {
      fullReset(window, this.config.now());
      return;
    }
    window.idleSubmitted = true;
    this.config.log(`[SpeakerStreams] Final resubmit for ${speakerInLog(window.speakerName)} after deferred close (${this.seconds(window)}s audio)`);
    void this.submit(window, 'deferred-final');
  }

  /** Finish the audio before a jump on a copy of the window, and start the window itself afresh. */
  private closeBeforeGap(window: SpeakerWindow): void {
    const before: SpeakerWindow = { ...window };
    fullReset(window, this.config.now());
    if (before.lastTranscript) publishConfirmed(before, before.lastTranscript, this.publisher());
    else if (!before.inFlight) void this.submit(before, 'input-gap');
  }

  private closeWith(window: SpeakerWindow, text: string): void {
    publishConfirmed(window, text, this.publisher());
    fullReset(window, this.config.now());
  }

  /** Publish each segment under its own times and go on after the last one. */
  private confirmPrefix(window: SpeakerWindow, segments: WhisperSegment[]): void {
    const baseMs = window.windowStartMs;
    const at = (sec: number) => baseMs + Math.floor(sec * 1000);
    const out = this.publisher();
    for (const segment of segments) {
      window.windowStartMs = at(segment.start);
      const text = segment.text.trim();
      if (!text || !out.confirmed) continue;
      if (this.config.isHallucination(text)) {
        this.config.log(`[SpeakerStreams] [FILTERED] Hallucination segment for ${speakerInLog(window.speakerName)}: ${text.length} characters`);
        continue;
      }
      publishSpan(window, text, window.windowStartMs, at(segment.end), out);
    }
    const endSec = segments[segments.length - 1].end;
    this.advance(window, endSec);
    window.windowStartMs = at(endSec);
  }

  private advance(window: SpeakerWindow, segmentEndSec?: number): void {
    dropConfirmedAudio(window, this.config.sampleRate, this.config.now(), segmentEndSec);
    this.config.log(`[SpeakerStreams] Offset advanced for ${speakerInLog(window.speakerName)} (total=${window.totalSamples}, trimmed to ${window.chunks.length} chunks)`);
  }

  private trimTail(window: SpeakerWindow, tMs: number): void {
    const startMs = window.windowStartMs;
    const dropped = trimTailAfter(window, tMs, this.config.sampleRate);
    if (dropped === 'boundary-before-window') {
      this.config.log(`[SpeakerStreams] trimTailAfter skipped for ${speakerInLog(window.speakerName)}: boundary ${tMs} <= windowStart ${startMs}`);
    } else if (dropped > 0) {
      this.config.log(`[SpeakerStreams] Boundary trim for ${speakerInLog(window.speakerName)}: dropped ${dropped.toFixed(2)}s past segmentation boundary`);
    }
  }
}

/** The config with every default filled in. */
function resolveConfig(config: GmeetCompatibleBufferConfig): ResolvedConfig {
  const tuning = {
    minAudioDuration: config.minAudioDuration ?? 2,
    submitInterval: config.submitInterval ?? 2,
    confirmThreshold: config.confirmThreshold ?? 2,
    maxBufferDuration: config.maxBufferDuration ?? 30,
    idleTimeoutSec: config.idleTimeoutSec ?? 15,
  };
  return {
    tuning,
    byLanguage: new Map(Object.entries(config.byLanguage ?? {}).map(([code, own]) => [code, { ...tuning, ...own }])),
    language: config.language,
    sampleRate: config.sampleRate ?? 16000,
    silenceRmsThreshold: config.silenceRmsThreshold ?? 0.0025,
    publishTrailingDraftAfterPrefix: config.publishTrailingDraftAfterPrefix ?? false,
    flushOnInputGap: config.flushOnInputGap ?? true,
    scheduleSubmissions: config.scheduleSubmissions ?? true,
    now: config.now ?? Date.now,
    log: config.logger ?? (() => undefined),
    isHallucination: config.isHallucination ?? ((text) => !text?.trim()),
  };
}
