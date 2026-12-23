import { longestCommonWordPrefix } from './local-agreement.js';

/**
 * Faithful shared reconstruction of Google Meet's transcription-window manager.
 *
 * Google Meet intentionally keeps its pipeline-local implementation intact in this release.
 * Microsoft Teams may consume this shared copy only after its continuous-audio parity proof.
 * Any later consolidation back into Google Meet is a separate release decision.
 *
 * The default runtime behavior below matches
 * core/meetings/modules/gmeet-pipeline/src/speaker-streams.ts. The only adaptations are
 * injected side effects (clock, logger, hallucination predicate), optional timer scheduling,
 * an opt-out for the GMeet-default batch-input gap guard, and a manual submission hook used by
 * deterministic replay. Those seams do not change the production defaults or confirmation/window
 * lifecycle.
 */

/**
 * Per-speaker audio buffer with offset-based sliding window.
 *
 * Two pointers track progress through a continuous audio stream:
 *   - confirmedSamples: audio before this has been confirmed and emitted
 *   - totalSamples: end of audio buffer
 *
 * Each Whisper submission sends only unconfirmed audio (confirmedSamples → totalSamples).
 * On confirmation, confirmedSamples advances — audio is trimmed from the front.
 * Buffer never fully resets during continuous speech. Full reset only on speaker
 * change or idle timeout.
 */

interface WhisperSegment {
  text: string;
  start: number;
  end: number;
}

interface SpeakerBuffer {
  speakerId: string;
  speakerName: string;
  chunks: Float32Array[];
  totalSamples: number;
  /** Samples already confirmed and emitted — next submission starts here */
  confirmedSamples: number;
  /**
   * The buffer's manual replay seam must preserve GMeet's per-stream timer semantics: the first
   * ordinary Whisper call is not due until one submit interval after the stream is created, and
   * later ordinary calls are separated by at least one interval. Forced close/finalization calls
   * deliberately bypass this deadline, matching GMeet's existing flush paths.
   */
  nextManualSubmitAtMs: number;
  lastTranscript: string;
  confirmCount: number;
  /** Word-level prefix confirmation: words from previous Whisper submission */
  lastWords: string[];
  inFlight: boolean;
  /** Wall-clock time (ms) when the current unconfirmed window started */
  windowStartMs: number;
  /** Wall-clock time (ms) when the buffer first started (for segment timing) */
  bufferStartMs: number;
  /** Monotonic sequence number for segment_id generation */
  sequenceNumber: number;
  /** Wall-clock time (ms) when audio was last fed */
  lastAudioTimestamp: number;
  /** Whether we already submitted a final idle attempt */
  idleSubmitted: boolean;
  /** Segmentation closed this buffer while a draft request was in flight:
   *  that response's text covers the pre-trim window — discard it and
   *  resubmit the owned (trimmed) audio as the final window. */
  pendingFinal: boolean;
  /** Samples inherited from a previous speaker via carry-forward */
  carryForwardSamples: number;
  /** Generation counter — incremented on full reset to detect stale responses */
  generation: number;
  /** Last confirmed text — passed as prompt to Whisper for context continuity */
  lastConfirmedText: string;
  /** The text of the OUTSTANDING (unconfirmed) live pending draft, or '' if none.
   *  Set every time onSegmentPending publishes a draft; cleared when that draft is
   *  finalized (re-emitted confirmed under the same id) or the buffer fully resets.
   *  A turn-close uses it to FINALIZE the draft so it never lingers as completed:false. */
  pendingDraftText: string;
  /** STT-detected (or invocation-forced, echoed by the service) language of the most recently
   *  accepted transcription result — stamped on every segment this buffer emits. Undefined until
   *  the first accepted result: undetected stays honest (never defaulted to 'en' here). */
  lastLanguage?: string;
  /** windowStartMs the outstanding pending draft was published under — its segment id.
   *  Finalizing re-emits the confirmed under THIS exact start so the consumer's
   *  upsert-by-id replaces the pending row (rather than appending a new id and
   *  leaving the draft dangling). */
  pendingDraftStartMs: number;
}

export type GmeetCompatibleSubmissionTrigger =
  | 'interval'
  | 'manual'
  | 'forced'
  | 'input-gap'
  | 'deferred-final';

/** The window values one language may have of its own. */
export type WindowTuning = Partial<Pick<GmeetCompatibleBufferConfig, 'minAudioDuration' | 'submitInterval' | 'confirmThreshold' | 'maxBufferDuration' | 'idleTimeoutSec'>>;

export interface GmeetCompatibleBufferConfig {
  /** Window values per language (a code such as `en`); what a language does not name is the value above.
   *  They apply from the moment the language is known. Default: none, every language runs the same. */
  byLanguage?: Record<string, WindowTuning>;
  /** The language the meeting is set to, read live; undefined while it is detected. */
  language?: () => string | undefined;
  /** Minimum unconfirmed audio before submission (seconds). Default: 2 */
  minAudioDuration?: number;
  /** Interval between submissions (seconds). Default: 2 */
  submitInterval?: number;
  /** Consecutive matches to confirm. Default: 2 */
  confirmThreshold?: number;
  /** Max total buffer size before force-flush (seconds). Default: 30 */
  maxBufferDuration?: number;
  /** Idle timeout — emit and reset after this many seconds of no audio. Default: 15 */
  idleTimeoutSec?: number;
  /** Sample rate. Default: 16000 */
  sampleRate?: number;
  /** #617: don't submit a window whose RMS energy is below this to Whisper — near-silent audio
   *  yields "YouTube-outro" hallucinations. Conservative default (well under speech) so it only
   *  drops true silence; the phrase-list filter is the language-agnostic backstop. Default: 0.0025 */
  silenceRmsThreshold?: number;
  /**
   * After LocalAgreement confirms leading Whisper segments, publish the remaining segment text as
   * the new pending tail. Default false preserves the copied GMeet behavior. Teams enables this
   * because its wall-clock witness proved the prefix early-return can hide available words for
   * longer than the 4–5 second live-update target.
   */
  publishTrailingDraftAfterPrefix?: boolean;
  /**
   * Flush when timestamped batch input jumps by more than two seconds. Default true preserves the
   * copied GMeet batch-feeder behavior. A caller that already owns continuous-turn boundaries may
   * disable it so feedAudio never creates a second, off-timer submission path.
   */
  flushOnInputGap?: boolean;
  /** Schedule the same wall-clock interval as Google Meet. Default: true. */
  scheduleSubmissions?: boolean;
  /** Deterministic replay clock. Default: Date.now. */
  now?: () => number;
  /** Side-effect injection only; behavior is otherwise unchanged. Default: no-op. */
  logger?: (message: string) => void;
  /** Google Meet injects its phrase/repetition filter here. Default: accept non-empty text. */
  isHallucination?: (text: string) => boolean;
}

/** Root-mean-square energy of a PCM window in [-1,1]; the near-silent oracle (#617). */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

export class GmeetCompatibleBuffer {
  private buffers: Map<string, SpeakerBuffer> = new Map();
  private timers: Map<string, ReturnType<typeof setInterval>> = new Map();
  private tuning: Required<WindowTuning>;
  private languageTuning = new Map<string, Required<WindowTuning>>();
  private language: (() => string | undefined) | undefined;
  /** The language last heard from anyone: what a stream starts with until its own is known. */
  private heardLanguage: string | undefined;
  private timerMs: Map<string, number> = new Map();
  private sampleRate: number;
  private silenceRmsThreshold: number;
  private publishTrailingDraftAfterPrefix: boolean;
  private flushOnInputGap: boolean;
  private scheduleSubmissions: boolean;
  private now: () => number;
  private log: (message: string) => void;
  private isHallucination: (text: string) => boolean;
  /** Audio carried forward from a flushed short segment — prepended to the next feedAudio call */
  private carryForward: Float32Array[] = [];
  /** Generation at time of last submission — used to detect stale responses after fullReset */
  private submitGeneration: Map<string, number> = new Map();

  /** Called when unconfirmed audio needs transcription. */
  onSegmentReady: ((
    speakerId: string,
    speakerName: string,
    audioBuffer: Float32Array,
    trigger?: GmeetCompatibleSubmissionTrigger,
  ) => void) | null = null;

  /** Called when a segment is confirmed and should be published. */
  onSegmentConfirmed: ((speakerId: string, speakerName: string, transcript: string, bufferStartMs: number, bufferEndMs: number, segmentId: string, language?: string) => void) | null = null;

  /** Called with the UNCONFIRMED forming tail after each submission (the "pending"
   *  draft) — parity with ChunkedTranscriber's publishPending, so the multistream
   *  (gmeet per-participant) path shows a live forming tail like the mixed path,
   *  not just confirmed text. Empty string ⇒ clear the speaker's draft. */
  onSegmentPending: ((speakerId: string, speakerName: string, text: string, bufferStartMs: number, language?: string) => void) | null = null;

  constructor(config?: GmeetCompatibleBufferConfig) {
    this.tuning = {
      minAudioDuration: config?.minAudioDuration ?? 2,
      submitInterval: config?.submitInterval ?? 2,
      confirmThreshold: config?.confirmThreshold ?? 2,
      maxBufferDuration: config?.maxBufferDuration ?? 30,
      idleTimeoutSec: config?.idleTimeoutSec ?? 15,
    };
    for (const [code, own] of Object.entries(config?.byLanguage ?? {})) this.languageTuning.set(code, { ...this.tuning, ...own });
    this.language = config?.language;
    this.sampleRate = config?.sampleRate ?? 16000;
    this.silenceRmsThreshold = config?.silenceRmsThreshold ?? 0.0025;
    this.publishTrailingDraftAfterPrefix = config?.publishTrailingDraftAfterPrefix ?? false;
    this.flushOnInputGap = config?.flushOnInputGap ?? true;
    this.scheduleSubmissions = config?.scheduleSubmissions ?? true;
    this.now = config?.now ?? Date.now;
    this.log = config?.logger ?? (() => undefined);
    this.isHallucination = config?.isHallucination ?? ((text) => !text?.trim());
  }

  /** The values this stream runs with now: its language's, else everyone's. */
  private tuningOf(buffer: SpeakerBuffer): Required<WindowTuning> {
    if (!this.languageTuning.size) return this.tuning;
    const code = (this.language?.() ?? buffer.lastLanguage ?? this.heardLanguage ?? '').toLowerCase().split('-')[0];
    return this.languageTuning.get(code) ?? this.tuning;
  }

  /** (Re)start a stream's submission timer when its interval is not the one it runs at. */
  private armTimer(buffer: SpeakerBuffer): void {
    const { speakerId } = buffer;
    const ms = this.tuningOf(buffer).submitInterval * 1000;
    if (this.timerMs.get(speakerId) === ms) return;
    const running = this.timers.get(speakerId);
    if (running) clearInterval(running);
    this.timers.set(speakerId, setInterval(() => this.trySubmit(speakerId), ms));
    this.timerMs.set(speakerId, ms);
  }

  addSpeaker(speakerId: string, speakerName: string): void {
    if (this.buffers.has(speakerId)) return;

    const now = this.now();
    this.buffers.set(speakerId, {
      speakerId,
      speakerName,
      chunks: [],
      totalSamples: 0,
      confirmedSamples: 0,
      nextManualSubmitAtMs: now,
      lastTranscript: '',
      confirmCount: 0,
      lastWords: [],
      inFlight: false,
      windowStartMs: now,
      bufferStartMs: now,
      sequenceNumber: 0,
      lastAudioTimestamp: now,
      idleSubmitted: false,
      pendingFinal: false,
      carryForwardSamples: 0,
      generation: 0,
      lastConfirmedText: '',
      pendingDraftText: '',
      pendingDraftStartMs: now,
    });

    const added = this.buffers.get(speakerId)!;
    added.nextManualSubmitAtMs = now + this.tuningOf(added).submitInterval * 1000;
    if (this.scheduleSubmissions) {
      this.armTimer(added);
    }

    this.log(`[SpeakerStreams] Added speaker "${speakerName}" (${speakerId})`);
  }

  /**
   * @param atMs Optional wall-clock time the audio was actually SPOKEN
   *             (turn start). Batch feeders (MixedAudioPipeline turns arrive
   *             seconds after speech, all at once) pass it so published
   *             segment times reflect speech time, not feed time. Live
   *             streamers omit it (feed time ≈ speech time).
   */
  feedAudio(speakerId: string, audioData: Float32Array, atMs?: number): void {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return;

    // Gap guard for batch feeders: turns of one speaker arrive separated by
    // other speakers' turns. Concatenating non-contiguous audio into one
    // buffer maps Whisper offsets onto a gapless timeline — the second turn's
    // words get stamped near the first turn's end instead of when they were
    // actually spoken, shuffling cross-speaker order. If the new audio is not
    // contiguous with what's buffered (>2s gap), flush the buffer first so
    // each contiguous stretch keeps a truthful time base.
    if (this.flushOnInputGap && atMs !== undefined && buffer.totalSamples > 0) {
      const bufferedEndMs = buffer.windowStartMs + (buffer.totalSamples / this.sampleRate) * 1000;
      if (atMs - bufferedEndMs > 2000) {
        // Detach the buffered stretch and finish it asynchronously on the
        // snapshot, then reset the live buffer NOW — the new turn must never
        // append to (or race with) the old stretch. fullReset() assigns fresh
        // arrays, so the snapshot keeps the old chunks untouched.
        const detached: SpeakerBuffer = { ...buffer };
        this.fullReset(buffer);
        if (detached.lastTranscript) {
          this.emitSegment(detached, detached.lastTranscript);
        } else if (detached.totalSamples - detached.confirmedSamples > 0 && !detached.inFlight) {
          void this.submitBuffer(detached, 'input-gap').then(() => {
            if (detached.lastTranscript) this.emitSegment(detached, detached.lastTranscript);
          }).catch((err: any) => {
            // P18 (ADR 0010): fail LOUD + attributed — never drop a transcription failure silently.
            // The typed STT fault carries `.kind` (unauthorized / payment_required / rate_limited / …).
            this.log(`[SpeakerStreams] [STT-FAULT] ${err?.kind ?? 'error'} on deferred close for ` +
                `"${detached.speakerName}": ${String(err?.message ?? err)} (audio dropped)`);
          });
        }
      }
    }

    // Set window start on first audio after reset — this ensures the segment's
    // start time reflects when the audio was actually spoken, not when the
    // buffer was cleared. Critical for speaker-mapper and cross-speaker order.
    if (buffer.totalSamples === 0) {
      buffer.windowStartMs = atMs ?? this.now();
      buffer.bufferStartMs = atMs ?? this.now();
    }

    buffer.chunks.push(audioData);
    buffer.totalSamples += audioData.length;
    buffer.lastAudioTimestamp = this.now();
    buffer.idleSubmitted = false;
  }

  /**
   * Handle Whisper result. Accepts individual Whisper segments for incremental
   * confirmation — stable leading segments are emitted individually rather than
   * waiting for the entire text to stabilize.
   *
   * @param segments - Whisper segments with text and timing. If empty/undefined,
   *                   falls back to full-text confirmation using transcript param.
   * @param segmentEndSec - end time (seconds) of the last segment Whisper returned,
   *                        relative to the start of the submitted audio.
   * @returns true if the result was accepted into the confirmation pipeline;
   *          false if it was discarded (stale generation, or a deferred-close
   *          finalization superseded it). Callers must NOT publish a pending
   *          draft for a rejected result — its text describes audio this
   *          buffer no longer owns.
   */
  handleTranscriptionResult(speakerId: string, transcript: string, segmentEndSec?: number, segments?: WhisperSegment[], language?: string): boolean {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return false;

    buffer.inFlight = false;

    // Discard stale responses: if the buffer was reset (generation bumped)
    // while a Whisper request was in flight, this response is for audio that
    // no longer exists. Accepting it would poison lastTranscript with text
    // from a previous segment.
    const submitGen = this.submitGeneration.get(speakerId);
    if (submitGen !== undefined && submitGen < buffer.generation) {
      return false;
    }

    // The window's language (STT-detected, or the forced code the service echoes back). Stamped
    // now — before any emit path below — so the very confirm this result triggers carries it.
    if (language) {
      buffer.lastLanguage = this.heardLanguage = language;
      if (this.scheduleSubmissions) this.armTimer(buffer);
    }

    // Segmentation closed this buffer while this request was in flight: the
    // text covers the pre-trim window (may include the next segment's audio).
    // Discard it and submit the owned audio as the final window.
    if (buffer.pendingFinal) {
      buffer.pendingFinal = false;
      if (this.unconfirmedSamples(buffer) === 0) {
        this.fullReset(buffer);
        return false;
      }
      buffer.idleSubmitted = true;
      this.log(`[SpeakerStreams] Final resubmit for "${buffer.speakerName}" after deferred close (${(this.unconfirmedSamples(buffer) / this.sampleRate).toFixed(1)}s audio)`);
      void this.submitBuffer(buffer, 'deferred-final');
      return false;
    }

    if (!transcript || transcript.trim().length === 0) {
      if (buffer.idleSubmitted) {
        // The FINAL re-transcription came back empty (VAD/Whisper drift), but we
        // already showed good text as pending. Finalize THAT instead of dropping
        // the turn — the "pending then lost" loss. emitSegment self-guards.
        if (buffer.lastTranscript) this.emitSegment(buffer, buffer.lastTranscript);
        this.fullReset(buffer);
      }
      return false;
    }

    const trimmed = transcript.trim();

    // Hallucination filter — drop known junk before it enters the confirmation pipeline
    if (this.isHallucination(trimmed)) {
      this.log(`[SpeakerStreams] [FILTERED] Hallucination for "${buffer.speakerName}": "${trimmed.substring(0, 60)}"`);
      if (buffer.idleSubmitted) {
        // The FINAL submit hallucinated, but earlier pending text was clean —
        // finalize the last good text rather than losing the whole turn.
        if (buffer.lastTranscript) this.emitSegment(buffer, buffer.lastTranscript);
        this.fullReset(buffer);
      }
      return false;
    }

    // Idle/flush submit — emit immediately, this is the last chance
    if (buffer.idleSubmitted) {
      this.emitSegment(buffer, trimmed);
      this.fullReset(buffer);
      return true;
    }

    // Word-level prefix confirmation (LocalAgreement-2, UFAL whisper_streaming).
    // Instead of comparing segment texts by position (which fails because Whisper
    // re-segments as the buffer grows), we concatenate all segments into words and
    // find the longest common prefix across consecutive submissions. This is robust
    // to segment boundary shifts — only the leading WORDS need to be stable.
    if (segments && segments.length > 0) {
      const currentWords = segments.flatMap(s => s.text.trim().split(/\s+/).filter(w => w.length > 0));
      const prevWords = buffer.lastWords;

      // Longest common word prefix across consecutive submissions (shared core).
      const prefixLen = longestCommonWordPrefix(currentWords, prevWords);

      buffer.lastWords = currentWords;

      // The live draft is published ONCE per submission, as the WHOLE forming window text, by the
      // full-text fall-through below — so a consumer that upserts by segment_id sees a single draft
      // that only grows. Emitting a second draft here (the unconfirmed tail, a shorter fragment under
      // the SAME id `key:round(windowStartMs)`) made the draft alternate full↔fragment → a visible
      // upsert flicker. The whole-window draft is the sole pending representation; confirmed prefixes
      // below are published separately as confirmed segments.

      // Confirm if prefix covers at least 1 word but NOT all current words
      // (trailing words are still forming and may change next submission).
      // With confirmThreshold=2, having a common prefix between 2 consecutive
      // submissions already satisfies the threshold.
      if (prefixLen > 0 && prefixLen < currentWords.length) {
        // Map confirmed prefix words back to full Whisper segments for timestamps.
        // Only emit segments whose words are entirely within the confirmed prefix.
        let wordsRemaining = prefixLen;
        let confirmedSegCount = 0;
        for (const seg of segments) {
          const segWordCount = seg.text.trim().split(/\s+/).filter(w => w.length > 0).length;
          if (wordsRemaining >= segWordCount) {
            wordsRemaining -= segWordCount;
            confirmedSegCount++;
          } else {
            break; // Partial segment — don't emit partial
          }
        }

        if (confirmedSegCount > 0) {
          const baseWindowMs = buffer.windowStartMs;
          for (let i = 0; i < confirmedSegCount; i++) {
            const seg = segments[i];
            buffer.windowStartMs = baseWindowMs + Math.floor(seg.start * 1000);
            const segEndMs = baseWindowMs + Math.floor(seg.end * 1000);
            if (!seg.text.trim() || !this.onSegmentConfirmed) continue;
            if (this.isHallucination(seg.text.trim())) {
              this.log(`[SpeakerStreams] [FILTERED] Hallucination segment for "${buffer.speakerName}": "${seg.text.trim().substring(0, 60)}"`);
              continue;
            }
            const segmentId = `${buffer.speakerId}:${buffer.sequenceNumber}`;
            this.onSegmentConfirmed(buffer.speakerId, buffer.speakerName, seg.text.trim(), buffer.windowStartMs, segEndMs, segmentId, buffer.lastLanguage);
            buffer.sequenceNumber++;
            buffer.lastConfirmedText = seg.text.trim();
          }
          const lastConfirmedSeg = segments[confirmedSegCount - 1];
          this.advanceOffset(buffer, lastConfirmedSeg.end);
          buffer.windowStartMs = baseWindowMs + Math.floor(lastConfirmedSeg.end * 1000);
          if (this.publishTrailingDraftAfterPrefix && this.onSegmentPending) {
            const trailingText = segments.slice(confirmedSegCount)
              .map((segment) => segment.text.trim())
              .filter(Boolean)
              .join(' ')
              .trim();
            if (trailingText) {
              buffer.pendingDraftText = trailingText;
              buffer.pendingDraftStartMs = buffer.windowStartMs;
              this.onSegmentPending(
                buffer.speakerId,
                buffer.speakerName,
                trailingText,
                buffer.windowStartMs,
                buffer.lastLanguage,
              );
            }
          }
          return true;
        }
      }

      // No prefix confirmed yet — fall through to full-text check
    }

    // Full string match — text must be identical across consecutive submissions.
    // Ensures Whisper has fully stabilized before we confirm and advance the offset.
    if (trimmed === buffer.lastTranscript) {
      buffer.confirmCount++;
    } else {
      buffer.lastTranscript = trimmed;
      buffer.confirmCount = 1;
    }

    if (buffer.confirmCount >= this.tuningOf(buffer).confirmThreshold) {
      // CONFIRMED — emit and advance offset to Whisper's segment boundary.
      this.emitSegment(buffer, trimmed);
      this.advanceOffset(buffer, segmentEndSec);
    } else if (this.onSegmentPending) {
      // Still forming — emit the whole draft as pending (no per-segment timing here).
      // Remember it (text + the id it went out under) so a turn-close can FINALIZE it
      // instead of leaving a dangling completed:false.
      buffer.pendingDraftText = trimmed;
      buffer.pendingDraftStartMs = buffer.windowStartMs;
      this.onSegmentPending(buffer.speakerId, buffer.speakerName, trimmed, buffer.windowStartMs, buffer.lastLanguage);
    }
    return true;
  }

  removeSpeaker(speakerId: string): void {
    const timer = this.timers.get(speakerId);
    if (timer) clearInterval(timer);
    this.timers.delete(speakerId);
    this.timerMs.delete(speakerId);

    const buffer = this.buffers.get(speakerId);
    if (buffer) {
      if (this.unconfirmedSamples(buffer) > 0 && buffer.lastTranscript) {
        this.emitSegment(buffer, buffer.lastTranscript);
      }
      // Finalize any still-outstanding pending draft (emitSegment above may have cleared it; if
      // not — e.g. no unconfirmed audio remained — this confirms it so no completed:false dangles).
      this.finalizePendingDraft(buffer);
    }

    this.buffers.delete(speakerId);
  }

  hasSpeaker(speakerId: string): boolean {
    return this.buffers.has(speakerId);
  }

  updateSpeakerName(speakerId: string, newName: string): boolean {
    const buffer = this.buffers.get(speakerId);
    if (!buffer || buffer.speakerName === newName) return false;
    this.log(`[SpeakerStreams] Updated speaker name "${buffer.speakerName}" → "${newName}" (${speakerId})`);
    buffer.speakerName = newName;
    return true;
  }

  getSpeakerName(speakerId: string): string | undefined {
    return this.buffers.get(speakerId)?.speakerName;
  }

  getSegmentId(speakerId: string): string {
    const buffer = this.buffers.get(speakerId);
    const seq = buffer?.sequenceNumber ?? 0;
    return `${speakerId}:${seq}`;
  }

  getActiveSpeakers(): string[] {
    return Array.from(this.buffers.keys());
  }

  getBufferStartMs(speakerId: string): number {
    return this.buffers.get(speakerId)?.windowStartMs ?? this.now();
  }

  getLastConfirmedText(speakerId: string): string {
    return this.buffers.get(speakerId)?.lastConfirmedText ?? '';
  }

  /**
   * Deterministic replay seam: ask the manager to run the same submit path now instead of waiting
   * for its interval. The default scheduled runtime never needs this method.
   */
  async requestTranscription(speakerId: string, force: boolean = false): Promise<boolean> {
    const buffer = this.buffers.get(speakerId);
    if (!buffer || buffer.inFlight) return false;
    if (!force && this.now() < buffer.nextManualSubmitAtMs) return false;
    if (!force && this.unconfirmedSamples(buffer) / this.sampleRate < this.tuningOf(buffer).minAudioDuration) return false;
    const requested = await this.submitBuffer(buffer, force ? 'forced' : 'manual');
    if (requested) buffer.nextManualSubmitAtMs = this.now() + this.tuningOf(buffer).submitInterval * 1000;
    return requested;
  }

  removeAll(): void {
    for (const speakerId of Array.from(this.buffers.keys())) {
      this.removeSpeaker(speakerId);
    }
  }

  /**
   * Force-flush on speaker change. If enough audio, emit and full reset.
   * If too short, keep chunks for the speaker's next turn.
   */
  /**
   * @param force - if true, flush regardless of minAudioDuration (end-of-stream)
   * @param trimAtMs - segmentation boundary (audio-time ms): audio after this
   *                   belongs to the NEXT segment buffer (the pipeline re-feeds
   *                   it there) — drop it here so the same frames are never
   *                   transcribed under both segments.
   */
  async flushSpeaker(speakerId: string, force: boolean = false, trimAtMs?: number): Promise<void> {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return;

    if (trimAtMs !== undefined) this.trimTailAfter(buffer, trimAtMs);
    if (buffer.totalSamples === 0) {
      // No audio owned, but a pending draft may still be dangling (the live "stale pending"
      // case: a draft formed, the window was trimmed/confirmed to empty, then the turn closes).
      // Finalize it so it doesn't linger as completed:false.
      this.finalizePendingDraft(buffer);
      this.fullReset(buffer);
      return;
    }

    const unconfirmedSec = this.unconfirmedSamples(buffer) / this.sampleRate;

    // Short audio on speaker change: submit to Whisper directly rather than
    // carry-forward. Carry-forward shifts word timestamps relative to the next
    // speaker's buffer start, which makes the speaker-mapper unable to attribute
    // carried words correctly. Direct submission preserves correct timing.

    // Have transcript — emit and reset
    if (buffer.lastTranscript) {
      this.emitSegment(buffer, buffer.lastTranscript);
      this.fullReset(buffer);
      return;
    }

    // Have audio but no transcript — final Whisper submit
    if (this.unconfirmedSamples(buffer) > 0) {
      if (buffer.inFlight) {
        // A draft request is in flight for the PRE-TRIM window. Discarding
        // the buffer here loses the whole segment's audio (multi-second
        // transcript holes). Instead: when the response lands, its text is
        // discarded and the owned audio resubmitted as the final window.
        buffer.pendingFinal = true;
        this.log(`[SpeakerStreams] Close while in-flight for "${buffer.speakerName}" — finalize deferred to response (${unconfirmedSec.toFixed(1)}s audio held)`);
        return;
      }
      buffer.idleSubmitted = true;
      this.log(`[SpeakerStreams] Flush-submit for "${buffer.speakerName}" (${unconfirmedSec.toFixed(1)}s audio, no transcript yet)`);
      await this.submitBuffer(buffer, 'forced');
      return;
    }

    this.finalizePendingDraft(buffer);
    this.fullReset(buffer);
  }

  // ── Private ──────────────────────────────────────────────────

  /**
   * TURN-CLOSE finalize: if the speaker has an OUTSTANDING unconfirmed pending draft,
   * confirm it (emit via onSegmentConfirmed) under the SAME segment id it was published
   * under, then CLEAR the draft (onSegmentPending "") so NO completed:false lingers.
   *
   * This is the source-side fix for the "stale pending" bug: the draft was published
   * under id `key:round(pendingDraftStartMs)`; if the turn closes via a path that emits
   * the final confirmed segment under a DIFFERENT id (windowStartMs advanced), or that
   * doesn't emit at all (no audio buffered, or emit deduped to a no-op), the consumer's
   * upsert-by-id never replaces the draft and it dangles forever. Finalizing under the
   * draft's own id guarantees the upsert replaces it; the explicit clear is belt-and-
   * suspenders so no completed:false survives even if the confirm is filtered/deduped.
   *
   * Idempotent: clears pendingDraftText, so a second call is a no-op. Callers invoke it
   * before fullReset on every close path.
   */
  private finalizePendingDraft(buffer: SpeakerBuffer): void {
    const text = buffer.pendingDraftText;
    if (!text) return;
    const startMs = buffer.pendingDraftStartMs;
    // Clear the tracking FIRST so emitSegment (called below) doesn't recurse/re-finalize.
    buffer.pendingDraftText = '';

    // Finalize: emit the draft text as a CONFIRMED segment under the draft's own id, so a
    // consumer upserting by id replaces the pending row in place. We bypass emitSegment's
    // dedup-vs-lastConfirmedText guard on purpose — the pending row carries this exact text
    // as completed:false and MUST be replaced by a completed:true row of the same id.
    if (text !== buffer.lastConfirmedText && this.onSegmentConfirmed && !this.isHallucination(text)) {
      const endMs = buffer.totalSamples > 0
        ? buffer.windowStartMs + (buffer.totalSamples / this.sampleRate) * 1000
        : startMs;
      this.onSegmentConfirmed(buffer.speakerId, buffer.speakerName, text, startMs, endMs, `${buffer.speakerId}:${buffer.sequenceNumber}`, buffer.lastLanguage);
      buffer.sequenceNumber++;
      buffer.lastConfirmedText = text;
    } else if (this.onSegmentPending) {
      // The text already went out confirmed (or is junk) — just CLEAR the dangling draft row
      // so no completed:false survives. Empty string ⇒ consumer drops the draft.
      this.onSegmentPending(buffer.speakerId, buffer.speakerName, '', startMs);
    }
  }

  private unconfirmedSamples(buffer: SpeakerBuffer): number {
    return buffer.totalSamples - buffer.confirmedSamples;
  }

  private async trySubmit(speakerId: string): Promise<void> {
    const buffer = this.buffers.get(speakerId);
    if (!buffer || buffer.inFlight) return;

    const unconfirmedSec = this.unconfirmedSamples(buffer) / this.sampleRate;
    const totalSec = buffer.totalSamples / this.sampleRate;
    const idleMs = this.now() - buffer.lastAudioTimestamp;

    // Idle timeout
    if (idleMs > this.tuningOf(buffer).idleTimeoutSec * 1000 && this.unconfirmedSamples(buffer) > 0) {
      if (!buffer.idleSubmitted) {
        buffer.idleSubmitted = true;
        this.log(`[SpeakerStreams] Idle submit for "${buffer.speakerName}" (${(idleMs/1000).toFixed(1)}s idle, final submission)`);
        await this.submitBuffer(buffer, 'interval');
        return;
      }
      if (!buffer.inFlight) {
        if (buffer.lastTranscript) {
          this.emitSegment(buffer, buffer.lastTranscript);
        }
        this.log(`[SpeakerStreams] Idle cleanup for "${buffer.speakerName}" (${(idleMs/1000).toFixed(1)}s idle)`);
        this.fullReset(buffer);
        return;
      }
      return;
    }

    // Buffer too large — force-flush or trim
    if (totalSec > this.tuningOf(buffer).maxBufferDuration) {
      if (buffer.confirmedSamples === 0) {
        // Nothing confirmed — confirmation never triggered. Force-flush whatever
        // transcript we have to prevent monolith segments (e.g. 120s+ buffer).
        if (buffer.lastTranscript) {
          this.log(`[SpeakerStreams] Hard cap force-flush for "${buffer.speakerName}" (${totalSec.toFixed(1)}s > ${this.tuningOf(buffer).maxBufferDuration}s, no confirmation)`);
          this.emitSegment(buffer, buffer.lastTranscript);
        }
        this.fullReset(buffer);
        return;
      }
      this.trimBuffer(buffer);
    }

    // Submit if enough unconfirmed audio
    if (unconfirmedSec >= this.tuningOf(buffer).minAudioDuration) {
      await this.submitBuffer(buffer, 'interval');
    }
  }

  /**
   * Submit only the UNCONFIRMED portion of the buffer to Whisper.
   * Audio before confirmedSamples has already been transcribed and emitted.
   * Near-silent windows (RMS < silenceRmsThreshold) are NOT submitted (#617) — silence yields
   * hallucinated boilerplate, so it never reaches Whisper.
   */
  private async submitBuffer(
    buffer: SpeakerBuffer,
    trigger: GmeetCompatibleSubmissionTrigger,
  ): Promise<boolean> {
    const unconfirmed = this.unconfirmedSamples(buffer);
    if (unconfirmed === 0 || !this.onSegmentReady) return false;

    // Build audio from confirmedSamples onward
    const combined = new Float32Array(unconfirmed);
    let dstOffset = 0;
    let samplesToSkip = buffer.confirmedSamples;

    for (const chunk of buffer.chunks) {
      if (samplesToSkip >= chunk.length) {
        samplesToSkip -= chunk.length;
        continue;
      }
      const start = samplesToSkip;
      samplesToSkip = 0;
      const toCopy = chunk.length - start;
      combined.set(chunk.subarray(start), dstOffset);
      dstOffset += toCopy;
    }

    // #617: near-silent guard. faster-whisper emits "YouTube-outro" boilerplate on silence
    // (ご視聴… / Abone… / "thanks for watching"), which then rides a phantom speaker with
    // out-of-order timestamps. This method's docstring long PROMISED "skips Whisper if silence" —
    // it was never implemented. Skip the submission (never set inFlight): the buffer stays, so a
    // later louder window submits normally, and the idle path (trySubmit) still emits any earlier
    // lastTranscript and resets. The phrase-list filter remains the language-agnostic backstop.
    if (rms(combined) < this.silenceRmsThreshold) {
      this.log(`[SpeakerStreams] [SILENT-SKIP] "${buffer.speakerName}" ${(unconfirmed / this.sampleRate).toFixed(1)}s window ` +
          `below RMS ${this.silenceRmsThreshold} — not submitting (no hallucination surface)`);
      return false;
    }

    buffer.inFlight = true;
    this.submitGeneration.set(buffer.speakerId, buffer.generation);

    try {
      this.onSegmentReady(buffer.speakerId, buffer.speakerName, combined, trigger);
      // Report that the callback was invoked, rather than inspecting `inFlight` after an await.
      // A fixture-cache hit may synchronously settle the callback's transcription promise and
      // clear `inFlight` before requestTranscription() resumes, but it was still a real Whisper
      // submission and must advance the manual seam's next-call deadline.
      return true;
    } catch (err: any) {
      buffer.inFlight = false;
      // P18: surface the transcription submit failure with its typed kind — do not swallow it.
      this.log(`[SpeakerStreams] [STT-FAULT] ${err?.kind ?? 'error'} submitting for ` +
          `"${buffer.speakerName}": ${String(err?.message ?? err)}`);
      return false;
    }
  }

  /**
   * Emit a confirmed segment. Does NOT reset the buffer — just publishes.
   */
  private emitSegment(buffer: SpeakerBuffer, text: string): void {
    if (!text || !this.onSegmentConfirmed) return;
    if (this.isHallucination(text)) {
      this.log(`[SpeakerStreams] [FILTERED] Hallucination in emit for "${buffer.speakerName}": "${text.substring(0, 60)}"`);
      return;
    }
    // Dedup: don't re-emit the same text that was just confirmed (acoustic echo / residual audio)
    if (text === buffer.lastConfirmedText) {
      this.log(`[SpeakerStreams] Dedup skip for "${buffer.speakerName}": "${text.substring(0, 50)}" (same as last confirmed)`);
      // The text is already confirmed, but a pending draft of it may still be dangling under a
      // DIFFERENT id — clear it so no completed:false lingers (the stale-pending bug's dedup case).
      this.clearStaleDraft(buffer, buffer.windowStartMs);
      return;
    }
    // Audio-time end via the buffer's gapless timeline — NOT this.now(),
    // which is submit/commit ARRIVAL time and overstates the span by the
    // whole commit lag (segments then visually overlap their successors).
    const endMs = buffer.totalSamples > 0
      ? buffer.windowStartMs + (buffer.totalSamples / this.sampleRate) * 1000
      : this.now();
    const segmentId = `${buffer.speakerId}:${buffer.sequenceNumber}`;
    this.onSegmentConfirmed(buffer.speakerId, buffer.speakerName, text, buffer.windowStartMs, endMs, segmentId, buffer.lastLanguage);
    buffer.sequenceNumber++;
    buffer.lastConfirmedText = text;
    // This confirmed segment supersedes the outstanding pending draft. If it went out under a
    // DIFFERENT id than the draft (windowStartMs advanced), the consumer's upsert-by-id won't
    // replace the draft — clear the stale draft row explicitly so it can't dangle as completed:false.
    this.clearStaleDraft(buffer, buffer.windowStartMs);
  }

  /**
   * Reconcile the outstanding pending draft after a confirmed emit at `confirmedStartMs`.
   * If the draft was published under a DIFFERENT id, emit an empty pending to drop that stale
   * row (the consumer keys drafts by `key:round(startMs)` and treats "" as a delete). Always
   * clears the in-memory tracking so finalizePendingDraft is a subsequent no-op.
   */
  private clearStaleDraft(buffer: SpeakerBuffer, confirmedStartMs: number): void {
    if (!buffer.pendingDraftText) return;
    const draftStartMs = buffer.pendingDraftStartMs;
    buffer.pendingDraftText = '';
    if (Math.round(draftStartMs) !== Math.round(confirmedStartMs) && this.onSegmentPending) {
      this.onSegmentPending(buffer.speakerId, buffer.speakerName, '', draftStartMs);
    }
  }

  /**
   * Advance the offset to Whisper's segment boundary. Trim confirmed audio.
   * The buffer continues — audio after the segment boundary stays for next submission.
   *
   * @param segmentEndSec - Whisper's last segment end time (seconds relative to
   *                        submitted audio start). If undefined, trims the full
   *                        unconfirmed window (fallback, loses boundary context).
   */
  private advanceOffset(buffer: SpeakerBuffer, segmentEndSec?: number): void {
    if (segmentEndSec !== undefined) {
      // Advance to Whisper's segment boundary — preserves audio context
      // after the boundary for the next submission
      const samplesToAdvance = Math.floor(segmentEndSec * this.sampleRate);
      buffer.confirmedSamples += Math.min(samplesToAdvance, this.unconfirmedSamples(buffer));

      // Keep remaining unconfirmed audio — it may contain real speech that
      // Whisper transcribed but wasn't confirmed yet. It will accumulate with
      // new audio until long enough for the next submission.
    } else {
      // Fallback: trim everything (old behavior, loses boundary words)
      buffer.confirmedSamples = buffer.totalSamples;
    }

    // Trim confirmed chunks from the front to free memory
    this.trimBuffer(buffer);

    // Reset confirmation state for the next segment window
    buffer.lastTranscript = '';
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.windowStartMs = this.now();
    // The window moved on; the prior pending draft (under the OLD windowStartMs) is superseded.
    // Drop the in-memory tracking so a later turn-close finalize can't re-emit this stale window's
    // text. We don't clear the consumer's draft row here (mid-stream) to avoid a live-edge flicker —
    // the next submission republishes the forming draft under the new id, and turn-close finalizes it.
    buffer.pendingDraftText = '';

    this.log(`[SpeakerStreams] Offset advanced for "${buffer.speakerName}" (confirmed=${buffer.confirmedSamples}, total=${buffer.totalSamples}, trimmed to ${buffer.chunks.length} chunks)`);
  }

  /**
   * Drop buffered audio AFTER an audio-time boundary (segmentation close).
   * The buffer's gapless timeline maps samples to windowStartMs + offset, so
   * everything past `tMs` is excess that streamed in during commit lag. Any
   * draft transcript described the untrimmed audio, so it is invalidated —
   * the flush that follows re-submits only the owned window.
   */
  private trimTailAfter(buffer: SpeakerBuffer, tMs: number): void {
    if (buffer.totalSamples === 0) return;
    const keep = Math.floor(((tMs - buffer.windowStartMs) / 1000) * this.sampleRate);
    if (keep >= buffer.totalSamples) return;
    if (keep <= 0) {
      // Boundary predates this window (offset drift or stale commit) — an
      // over-trim would discard real speech; keeping it only risks one
      // duplicated segment. Keep.
      this.log(`[SpeakerStreams] trimTailAfter skipped for "${buffer.speakerName}": boundary ${tMs} <= windowStart ${buffer.windowStartMs}`);
      return;
    }
    let excess = buffer.totalSamples - keep;
    const droppedSec = excess / this.sampleRate;
    while (excess > 0 && buffer.chunks.length > 0) {
      const last = buffer.chunks[buffer.chunks.length - 1];
      if (last.length <= excess) {
        excess -= last.length;
        buffer.chunks.pop();
      } else {
        buffer.chunks[buffer.chunks.length - 1] = last.subarray(0, last.length - excess);
        excess = 0;
      }
    }
    buffer.totalSamples = keep;
    if (buffer.confirmedSamples > keep) buffer.confirmedSamples = keep;
    buffer.lastTranscript = '';
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    this.log(`[SpeakerStreams] Boundary trim for "${buffer.speakerName}": dropped ${droppedSec.toFixed(2)}s past segmentation boundary`);
  }

  /**
   * Trim confirmed audio chunks from the front of the buffer.
   * Keeps all unconfirmed audio intact.
   */
  private trimBuffer(buffer: SpeakerBuffer): void {
    if (buffer.confirmedSamples === 0) return;

    let samplesToTrim = buffer.confirmedSamples;
    const newChunks: Float32Array[] = [];

    for (const chunk of buffer.chunks) {
      if (samplesToTrim >= chunk.length) {
        samplesToTrim -= chunk.length;
        continue;
      }
      if (samplesToTrim > 0) {
        // Partial chunk — keep the tail
        newChunks.push(chunk.subarray(samplesToTrim));
        samplesToTrim = 0;
      } else {
        newChunks.push(chunk);
      }
    }

    buffer.chunks = newChunks;
    buffer.totalSamples -= buffer.confirmedSamples;
    buffer.confirmedSamples = 0;
  }

  /**
   * Full reset — discard everything. Used on speaker change and idle cleanup.
   */
  private fullReset(buffer: SpeakerBuffer): void {
    buffer.chunks = [];
    buffer.totalSamples = 0;
    buffer.confirmedSamples = 0;
    buffer.lastTranscript = '';
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.inFlight = false;
    buffer.windowStartMs = this.now();
    buffer.bufferStartMs = this.now();
    buffer.lastAudioTimestamp = this.now();
    buffer.idleSubmitted = false;
    buffer.pendingFinal = false;
    buffer.carryForwardSamples = 0;
    buffer.generation++;
  }
}
