import { log } from '../log.js';
import { isHallucination } from '../hallucinations/filter.js';
import {
  LEVEL_STEPS, VOICE_TEXT_OVER_SILENCE, VOICE_WITHOUT_TEXT, VOICE_WITHOUT_TEXT_SEC, isMusicMarker, levelAt, levelStep,
  voicedSeconds,
} from '@vexa/transcribe-whisper';
import { longestCommonWordPrefix, speakerInLog } from '@vexa/transcribe-buffer';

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

/** One transcription request still owed an answer. A buffer may have several: when the newest one
 *  outlives its stall threshold, another is sent beside it, so one slow request never holds up the
 *  speaker's later audio. Answers are accepted in request order; an older answer arriving after a
 *  newer one was accepted describes a window that has moved on, and is dropped. */
interface PendingRequest {
  seq: number;
  /** Buffer generation the request went out under (a full reset makes it stale). */
  generation: number;
  /** Stretch-absolute sample its window started at; an answer is only valid against the same start. */
  baseAbs: number;
  sentAtMs: number;
  audioSec: number;
  /** A newer request was accepted or a final went out: this answer, when it comes, is not used. */
  superseded: boolean;
  /** Sent again beside a stalled request. A stream has at most one of these owed at a time. */
  duplicate?: boolean;
  /** Under the level gates, or a short stretch: sent only because a voice was heard in it (see
   *  `quietVoice`, `minFinalAudioSec`). */
  quietVoiceOnly: boolean;
}

/** The STT client's back-pressure, as the lane reads it (structural; the client's shared gate). */
export interface SttPressureView {
  /** True while the client is holding requests (overload pause, open breaker, queue). */
  backingOff(): boolean;
  /** Wall-clock ms at which the most recent hold ended (0 if none). */
  lastBackoffEndMs(): number;
}

/** A stretch of captured audio that will never be transcribed, by capture time. */
export interface MissingRange {
  speakerName: string;
  startMs: number;
  endMs: number;
  reason: string;
}

interface SpeakerBuffer {
  speakerId: string;
  /** The key a transcription request for this buffer is routed back by (the first argument of
   *  `onSegmentReady`, passed back to `handleTranscriptionResult`). The speaker id until the live
   *  buffer is detached; a detached stretch keeps the key its in-flight request went out under, and
   *  the live buffer continues under a fresh one, so neither response lands on the other's audio. */
  routeKey: string;
  /** A detached stretch: receives no more audio, finishes its own final request, then is forgotten. */
  retired: boolean;
  /** The next request this buffer sends is a stall duplicate (set and cleared around one submit). */
  markNextDuplicate?: boolean;
  /** Generation this buffer's outstanding request was issued under (stale-response guard). */
  submitGeneration?: number;
  /** Samples trimmed from the front of this stretch so far — maps buffer indices to stretch-absolute
   *  ones for the coverage counter. */
  absBase: number;
  /** Stretch-absolute sample index up to which audio has been submitted at least once. */
  submittedAbsEnd: number;
  speakerName: string;
  chunks: Float32Array[];
  /** Capture time (ms) of each chunk's first sample, parallel to `chunks`. Segment and window times
   *  are read from it only with `callbackStampedFrames`. */
  chunkStartMs: number[];
  totalSamples: number;
  /** Samples already confirmed and emitted — next submission starts here */
  confirmedSamples: number;
  lastTranscript: string;
  /** The answer being handled now is to a request sent only because a voice was heard in it… */
  answerQuiet: boolean;
  /** …and that request carried this many samples from `confirmedSamples` (all of them when the answer
   *  belongs to no recorded request). */
  answerSamples: number;
  confirmCount: number;
  /** Word-level prefix confirmation: words from previous Whisper submission */
  lastWords: string[];
  /** At least one request that has not been superseded is still owed an answer. */
  inFlight: boolean;
  /** Every request still owed an answer, by request number (superseded ones included until they
   *  answer or fail, so they count against the in-flight bound). */
  outstanding: Map<number, PendingRequest>;
  /** Request number of the newest accepted answer; older answers are dropped. */
  lastAcceptedSeq: number;
  /** Position in the speaker's timeline: a buffer's confirmed text is published only after every
   *  earlier stretch of the same speaker has published its own (or was released as a gap). */
  order: number;
  /** Publication-order group: stretches in one group publish in timeline order. The speaker id unless
   *  the caller groups several speaker ids (successive turns of one channel) together. */
  orderGroup: string;
  /** A detached stretch whose final window failed: when it is sent again. The audio is kept. */
  retryAtMs?: number;
  /** The final window waits for its retry because the service said it is overloaded. */
  refused?: boolean;
  /** Failed final attempts so far (drives the backoff). */
  finalFailures: number;
  /** Detached at (ms): bounds how long later speech waits behind this stretch. */
  detachedAtMs?: number;
  /** Later speech no longer waits for this stretch (it took too long); it publishes when it lands. */
  gapReleased: boolean;
  /** Capture time the current run of quiet frames began (undefined while speech arrives). */
  quietSinceMs?: number;
  /** Speech has arrived since the last pause-final. */
  voicedSinceFinal?: boolean;
  /** The most recent window sent to STT carried speech-level audio (short answers are then real). */
  lastSubmitVoiced?: boolean;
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
  /** Caller-clock end (ms) of the most recently fed stamped frame. Read by the input-gap guard
   *  only when the feeder stamps frames at capture-callback time (`callbackStampedFrames`). */
  lastFedEndMs?: number;
  /** Buffered-sample index the latest transcription request covered up to (its window end). */
  submittedEndSample?: number;
  /** Window end of the request whose text is `lastTranscript`. Read by the turn-close flush only
   *  with `callbackStampedFrames`: the flush emits that text only when it covers every buffered sample. */
  lastTranscriptEndSample?: number;
  /** A hard-cap request is in flight for the window ending at this buffered-sample index
   *  (`callbackStampedFrames` only); its response finalizes that window and keeps the rest. */
  capCutSample?: number;
  /** The request whose answer the speech client cut text from as placed over silence. */
  overSilenceSeq?: number;
  /** Stretch-absolute sample ranges already counted as cut over silence: a window sent again is not counted twice. */
  overSilenceCounted?: [number, number][];
}

/** The window values one language may have of its own. */
export type WindowTuning = Partial<Pick<SpeakerStreamManagerConfig, 'minAudioDuration' | 'submitInterval' | 'confirmThreshold' | 'maxBufferDuration' | 'idleTimeoutSec' | 'minFinalAudioSec' | 'pauseFinalMs'>>;

export interface SpeakerStreamManagerConfig {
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
  /** Don't submit a window whose RMS energy is below this to Whisper — near-silent audio
   *  yields "YouTube-outro" hallucinations. Conservative default (well under speech) so it only
   *  drops true silence; the phrase-list filter is the language-agnostic backstop. Default: 0.0025 */
  silenceRmsThreshold?: number;
  /** The feeder stamps every frame at capture-callback time, so consecutive frames can be spaced
   *  wider than the audio they carry when callbacks arrive late or are lost (Zoom per-track capture
   *  on a starved page). The input-gap guard then measures from the end of the PREVIOUS
   *  frame, on that one clock, instead of from `windowStartMs + buffered samples`, which such a
   *  feeder outruns by construction. A turn close also emits the last transcript only when that
   *  transcript covers every buffered sample, and otherwise submits the whole window as the final
   *  one. Segment and window times are read from each frame's own stamp rather than from a gapless
   *  sample count, so a turn whose frames cover only part of its wall time keeps its timeline. At the
   *  hard cap, the window up to its quietest late frame is finalized from its own request and the
   *  audio after that cut stays buffered. Opt-in; default false keeps every other feeder's behaviour. */
  callbackStampedFrames?: boolean;
  /** A stretch whose whole audio is shorter than this goes out as a final window (turn close, idle,
   *  input-gap detach; the sub-second tail of a longer turn is always sent) only when it holds a quarter
   *  second (or speechGateSec, if longer) of a voice, judged by pitch, and has no text yet. STT invents
   *  phrases like "Thank you." for sub-second fragments, so its request is marked and its answer judged
   *  as a quiet voice's is (`quietVoice`), whether or not that is on. The seconds not sent are counted
   *  as `shortSec`, never silently. Default: 1 */
  minFinalAudioSec?: number;
  /** Bound on the unconfirmed audio one speaker may hold while its request is in flight (seconds).
   *  Slow STT never drops audio below it; past it new frames are dropped and logged loudly with the
   *  seconds lost. Default: 300 */
  maxHeldAudioSec?: number;
  /** A request unanswered for max(sttStallMinMs, sttStallFactor × its audio seconds) is STALLED:
   *  the speaker's current window is sent again beside it, so one slow request never blocks the
   *  audio behind it. Default 10000. */
  sttStallMinMs?: number;
  /** See `sttStallMinMs`. Default 2. */
  sttStallFactor?: number;
  /** Bound on requests one buffer may have owed at once (stalled ones included). Default 3. */
  maxInFlightPerSpeaker?: number;
  /** A final window that fails (after the client's own retries) is KEPT and sent again after
   *  finalRetryBaseMs, doubling up to finalRetryMaxMs, for as long as the lane runs; one that an overloaded
   *  service refused does not double. Defaults 5000 / 60000. */
  finalRetryBaseMs?: number;
  finalRetryMaxMs?: number;
  /** How long later speech of a speaker waits, unpublished, behind an earlier stretch still being
   *  transcribed (ms). Past it the later text publishes and the earlier fills in when it lands.
   *  Default 120000. */
  orderHoldMs?: number;
  /** End-of-utterance final: once a speaker's frames have been quiet (below silenceRmsThreshold) for
   *  this long after speech, the window so far is sent once as a FINAL and the buffer continues
   *  from empty — a continuous stream (a voice note's microphone) never waits for agreement or the
   *  hard cap to publish. 0 disables. Default 0. */
  pauseFinalMs?: number;
  /** Pipelined drafts: send the current window every submitInterval even while earlier requests
   *  are in flight (up to maxInFlightPerSpeaker); the newest valid answer wins. A fresh draft then
   *  lands about every submitInterval instead of every round trip. Default false. */
  pipelineDrafts?: boolean;
  /** Speech gate: a window is sent only when it holds at least this much audio (seconds) clearly above
   *  the speaker's own noise floor (4× it, and above silenceRmsThreshold). Room noise alone — a fan, a
   *  hum, a far keyboard — never reaches STT, which otherwise invents text for it. 0 disables.
   *  Default 0.25. */
  speechGateSec?: number;
  /** Also send a window the speech gate or silenceRmsThreshold rejects when it holds a quarter second
   *  (or speechGateSec, if longer) of a voice, judged by pitch and not by loudness. For a lane whose
   *  speakers' silence is never delivered: a short turn there may hold no quiet frame, the noise floor
   *  stays at its assumed start, and a quiet microphone is taken for room noise. Such a window goes out
   *  only as a final (idle, turn close, hard cap), and only when none of it has text yet; its request is
   *  marked (`onSegmentReady`'s quietVoiceOnly). One answer for it is used: published from its own
   *  segments, each ending within the audio sent, or not at all; never as a draft and never compared
   *  with another answer. A request may still go out more than once (a stalled one sent again beside
   *  it, a deferred close, a retried fault), and the first answer accepted confirms that audio, so no
   *  later answer is used for it. Default false. */
  quietVoice?: boolean;
  /** The STT client's back-pressure. While it is backing off no window is sent again beside a
   *  stalled one and no pipelined draft goes out, and a request's stall clock starts no earlier than
   *  the end of the hold — time spent held is not a slow STT. */
  sttPressure?: SttPressureView;
}

/** How far transcription is behind capture, for a UI that must tell a quiet speaker from a slow STT. */
export interface ProgressStats {
  /** Seconds of captured audio not yet resolved (transcribed, judged silent, skipped or lost). */
  backlogSec: number;
  /** Seconds since the last frame above the silence threshold (wall clock); 0 while speech arrives.
   *  -1 when no voiced frame has been seen. */
  silentForSec: number;
}

/** Seconds of audio per outcome, for one manager (one meeting's lane). `captured` is every fed
 *  sample; `submitted` counts each sample once however many requests it rode in; the remaining
 *  buckets say where captured audio ended up once its stretch was finished. */
export interface CoverageStats {
  capturedSec: number;
  submittedSec: number;
  transcribedSec: number;
  /** Silent, or STT returned nothing / only a filtered hallucination for it. */
  noSpeechSec: number;
  /** Final windows under `minFinalAudioSec`, not submitted. */
  shortSec: number;
  /** Lost: an STT fault after retries, the held-audio cap, or removal with untranscribed audio. */
  droppedSec: number;
  /** RMS of the loudest frame captured. */
  loudestRms: number;
  /** RMS of the loudest window skipped as holding no speech: silence, or something worth a look. */
  loudestSkippedRms: number;
  /** The middle and the 10th percentile of the RMS of the frames at or above the silence level
   *  (`silenceRmsThreshold`), weighted by their length; 0 with none. A level, not a voice check: steady
   *  noise above that level counts too. */
  activeRmsP50: number;
  activeRmsP10: number;
  /** Seconds of audio sent in a final whose text the speech client cut as placed over silence, each second once. */
  overSilenceSec: number;
}

/** The same three numbers for one speaker lane (a channel, all its turns), and its seconds at or above
 *  the silence level. `lane` is the lane's key in the manager. */
export interface LaneLevels {
  lane: string;
  activeSec: number;
  activeRmsP50: number;
  activeRmsP10: number;
  overSilenceSec: number;
}

export { VOICE_TEXT_OVER_SILENCE, VOICE_WITHOUT_TEXT };


type Outcome = 'transcribed' | 'no-speech' | 'short' | 'dropped' | 'moved';

/** The least voice a quiet window or a short stretch must hold to be sent (see `quietVoice`, `minFinalAudioSec`). */
const QUIET_VOICE_SEC = Number((typeof process !== 'undefined' && process.env?.VEXA_QUIET_VOICE_SEC) || 0.25);

/** Root-mean-square energy of a PCM window in [-1,1]; below the threshold a window is silence. */
export function rms(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/** Window RMS at or above which the audio is speech, not near-silence (short answers are then real). */
const VOICED_RMS = Number((typeof process !== 'undefined' && process.env?.VEXA_VOICED_RMS) || 0.01);

const wordKey = (w: string) => w.toLowerCase().replace(/[^\p{L}\p{N}']+/gu, '');

/** Whisper loops on a token ("12 12 12 12") and re-emits its prompt's tail at the start of the next
 *  window. Collapse a run of 3+ identical words to one, and drop a leading run of 2+ words that
 *  repeats the end of the text already confirmed for this speaker. */
export function cleanRepeats(text: string, previous: string): string {
  const words = text.trim().split(/\s+/).filter(Boolean);
  const out: string[] = [];
  for (let i = 0; i < words.length;) {
    let j = i + 1;
    while (j < words.length && wordKey(words[j]) !== '' && wordKey(words[j]) === wordKey(words[i])) j++;
    out.push(...(j - i >= 3 ? [words[j - 1]] : words.slice(i, j)));
    i = j;
  }
  const prev = previous.trim().split(/\s+/).filter(Boolean).map(wordKey);
  for (let k = Math.min(prev.length, out.length); k >= 2; k--) {
    let same = true;
    for (let m = 0; m < k && same; m++) same = wordKey(out[m]) === prev[prev.length - k + m];
    if (same) return out.slice(k).join(' ');
  }
  return out.join(' ');
}

export class SpeakerStreamManager {
  /** Detached stretches one speaker may have finishing at once; past it the live window extends. */
  static readonly MAX_DETACHED_PER_SPEAKER = 4;
  private buffers: Map<string, SpeakerBuffer> = new Map();
  private timers: Map<string, ReturnType<typeof setInterval>> = new Map();
  private tuning: Required<WindowTuning>;
  private languageTuning = new Map<string, Required<WindowTuning>>();
  private language: (() => string | undefined) | undefined;
  /** The language last heard from anyone: what a stream starts with until its own is known. */
  private heardLanguage: string | undefined;
  private timerMs: Map<string, number> = new Map();
  private sampleRate: number;
  readonly silenceRmsThreshold: number;
  private callbackStampedFrames: boolean;
  private maxHeldAudioSec: number;
  private sttStallMinMs: number;
  private sttStallFactor: number;
  private maxInFlight: number;
  private finalRetryBaseMs: number;
  private finalRetryMaxMs: number;
  private orderHoldMs: number;
  private pipelineDrafts: boolean;
  private speechGateSec: number;
  private quietVoice: boolean;
  /** Per speaker: a slowly adapting noise floor (frame RMS), the baseline the speech gate measures against. */
  private noiseFloor = new Map<string, number>();
  private sttPressure: SttPressureView | undefined;
  /** Captured audio that will never be transcribed, by capture time (merged when contiguous). */
  private missing: MissingRange[] = [];
  private orderSeq = 0;
  /** Confirmed segments waiting for an earlier stretch of the same speaker to publish first. */
  private held: { buffer: SpeakerBuffer; deliver: () => void }[] = [];
  /** One manager-level tick for detached stretches (stall resends, retries, order holds). */
  private sweepTimer: ReturnType<typeof setInterval> | undefined;
  /** Request numbers, manager-wide (they name requests in log lines). */
  private requestSeq = 0;
  /** Wall-clock time (ms) of the last voiced frame fed, any speaker. */
  private lastVoicedAtMs: number | undefined;
  /** Every buffer that can still receive a transcription response, by route key: the live buffers
   *  and the detached stretches still finishing. */
  private routes: Map<string, SpeakerBuffer> = new Map();
  private routeSeq = 0;
  private stats = { captured: 0, submitted: 0, transcribed: 0, noSpeech: 0, short: 0, dropped: 0 };
  private loudestRms = 0;
  private loudestSkippedRms = 0;
  /** Per speaker lane: samples of frames at or above the silence level by level step, and samples cut as over silence. */
  private levels = new Map<string, { steps: Float64Array; overSilence: number }>();
  /** Rate limit for the held-audio-cap loss line (ms timestamp of the last one). */
  private lastCapLossLogMs = 0;
  private capLossSinceLog = 0;
  /** Audio carried forward from a flushed short segment — prepended to the next feedAudio call */
  private carryForward: Float32Array[] = [];

  /** Called when unconfirmed audio needs transcription. `quietVoiceOnly`: the level gates or its length
   *  would have held this final window back; only text with times and a good score may be taken from its answer. */
  onSegmentReady: ((speakerId: string, speakerName: string, audioBuffer: Float32Array, requestId: number, quietVoiceOnly: boolean) => void) | null = null;

  /** Called when a segment is confirmed and should be published. `quietVoiceOnly`: one segment of the
   *  answer to such a request, its times its own; it is final as it is. */
  onSegmentConfirmed: ((speakerId: string, speakerName: string, transcript: string, bufferStartMs: number, bufferEndMs: number, segmentId: string, language: string | undefined, quietVoiceOnly: boolean) => void) | null = null;

  /** Called with the UNCONFIRMED forming tail after each submission (the "pending"
   *  draft) — parity with ChunkedTranscriber's publishPending, so the multistream
   *  (gmeet per-participant) path shows a live forming tail like the mixed path,
   *  not just confirmed text. Empty string ⇒ clear the speaker's draft. */
  onSegmentPending: ((speakerId: string, speakerName: string, text: string, bufferStartMs: number, language?: string) => void) | null = null;

  constructor(config?: SpeakerStreamManagerConfig) {
    this.tuning = {
      minAudioDuration: config?.minAudioDuration ?? 2,
      submitInterval: config?.submitInterval ?? 2,
      confirmThreshold: config?.confirmThreshold ?? 2,
      maxBufferDuration: config?.maxBufferDuration ?? 30,
      idleTimeoutSec: config?.idleTimeoutSec ?? 15,
      minFinalAudioSec: config?.minFinalAudioSec ?? 1,
      pauseFinalMs: config?.pauseFinalMs ?? 0,
    };
    for (const [code, own] of Object.entries(config?.byLanguage ?? {})) this.languageTuning.set(code, { ...this.tuning, ...own });
    this.language = config?.language;
    this.sampleRate = config?.sampleRate ?? 16000;
    this.silenceRmsThreshold = config?.silenceRmsThreshold ?? 0.0025;
    this.callbackStampedFrames = config?.callbackStampedFrames ?? false;
    this.maxHeldAudioSec = config?.maxHeldAudioSec ?? 300;
    this.sttStallMinMs = config?.sttStallMinMs ?? 10_000;
    this.sttStallFactor = config?.sttStallFactor ?? 2;
    this.maxInFlight = Math.max(1, config?.maxInFlightPerSpeaker ?? 3);
    this.finalRetryBaseMs = config?.finalRetryBaseMs ?? 5000;
    this.finalRetryMaxMs = config?.finalRetryMaxMs ?? 60_000;
    this.orderHoldMs = config?.orderHoldMs ?? 120_000;
    this.pipelineDrafts = config?.pipelineDrafts ?? false;
    this.speechGateSec = config?.speechGateSec ?? 0.25;
    this.quietVoice = config?.quietVoice ?? false;
    this.sttPressure = config?.sttPressure;
  }

  /** Every stretch of captured audio that will never be transcribed (the held-audio bound, a lane
   *  closed with audio still owed), by capture time — a loss is a marked range, never silent. */
  missingRanges(): MissingRange[] {
    return this.missing.map((r) => ({ ...r }));
  }

  private markMissing(speakerName: string, startMs: number, endMs: number, reason: string): void {
    if (!(endMs > startMs)) return;
    const last = this.missing[this.missing.length - 1];
    // Contiguous with, or overlapping, the last range of the same speaker and reason: one range.
    if (last && last.speakerName === speakerName && last.reason === reason && startMs - last.endMs <= 50 && last.startMs - endMs <= 50) {
      last.startMs = Math.min(last.startMs, startMs);
      last.endMs = Math.max(last.endMs, endMs);
      return;
    }
    this.missing.push({ speakerName, startMs, endMs, reason });
  }

  /** True while any audio is still owed a transcript: a request in flight, a window waiting for its
   *  retry, or unconfirmed audio in any buffer or detached stretch. */
  hasUnfinished(): boolean {
    for (const b of this.routes.values()) {
      if (b.inFlight || b.retryAtMs !== undefined || b.pendingFinal || this.unconfirmedSamples(b) > 0) return true;
    }
    return false;
  }

  /** True while an overloaded service keeps a finished window waiting: it refused the window, or the client held
   *  requests after the window was due. Drafts and second recognitions then stay back, for what they would say
   *  comes with a finished window anyway and each takes a slot that one needs. */
  finalsWait(): boolean {
    for (const b of this.routes.values()) {
      if (b.retryAtMs !== undefined && b.refused) return true;
      if (!b.inFlight || !(b.idleSubmitted || b.pendingFinal)) continue;
      if (this.sttPressure?.backingOff()) return true;
      const heldUntil = this.sttPressure?.lastBackoffEndMs() ?? 0;
      for (const r of b.outstanding.values()) if (!r.superseded && heldUntil > r.sentAtMs) return true;
    }
    return false;
  }

  /** Send every window waiting for a retry now (the final pass at the end of a note or meeting). */
  retryNow(): void {
    for (const b of Array.from(this.routes.values())) {
      if (b.retryAtMs !== undefined && !b.inFlight) {
        b.retryAtMs = undefined;
        void this.finalSubmit(b, `final pass, attempt ${b.finalFailures + 1}`);
      }
    }
  }

  /** How far transcription is behind capture (see ProgressStats). */
  progress(): ProgressStats {
    const s = this.stats;
    const resolved = s.transcribed + s.noSpeech + s.short + s.dropped;
    const backlog = Math.max(0, s.captured - resolved);
    return {
      backlogSec: Math.round((backlog / this.sampleRate) * 10) / 10,
      silentForSec: this.lastVoicedAtMs === undefined ? -1
        : Math.round(Math.max(0, Date.now() - this.lastVoicedAtMs) / 100) / 10,
    };
  }

  /** Seconds of audio captured / submitted / transcribed / skipped / dropped so far. */
  coverage(): CoverageStats {
    const sec = (n: number) => Math.round((n / this.sampleRate) * 10) / 10;
    return {
      capturedSec: sec(this.stats.captured),
      submittedSec: sec(this.stats.submitted),
      transcribedSec: sec(this.stats.transcribed),
      noSpeechSec: sec(this.stats.noSpeech),
      shortSec: sec(this.stats.short),
      droppedSec: sec(this.stats.dropped),
      loudestRms: Math.round(this.loudestRms * 1e4) / 1e4,
      loudestSkippedRms: Math.round(this.loudestSkippedRms * 1e4) / 1e4,
      ...this.levelsOver([...this.levels.values()]),
    };
  }

  /** Per speaker lane: how loud its frames at or above the silence level were, and how much was cut as over silence. */
  laneLevels(): LaneLevels[] {
    return [...this.levels].map(([lane, l]) => ({
      lane, activeSec: Math.round((l.steps.reduce((n, v) => n + v, 0) / this.sampleRate) * 10) / 10, ...this.levelsOver([l]),
    }));
  }

  private levelsOver(lanes: { steps: Float64Array; overSilence: number }[]): Pick<CoverageStats, 'activeRmsP50' | 'activeRmsP10' | 'overSilenceSec'> {
    const steps = new Float64Array(LEVEL_STEPS);
    for (const l of lanes) for (let i = 0; i < LEVEL_STEPS; i++) steps[i] += l.steps[i];
    const cut = lanes.reduce((n, l) => n + l.overSilence, 0);
    return { activeRmsP50: levelAt(steps, 0.5), activeRmsP10: levelAt(steps, 0.1), overSilenceSec: Math.round((cut / this.sampleRate) * 10) / 10 };
  }

  private levelsOf(lane: string): { steps: Float64Array; overSilence: number } {
    let l = this.levels.get(lane);
    if (!l) this.levels.set(lane, l = { steps: new Float64Array(LEVEL_STEPS), overSilence: 0 });
    return l;
  }

  /** True when the speaker's turn owes nothing more: no request in flight, no deferred final, no
   *  unconfirmed audio, and no detached stretch of it still finishing. A closed turn is removed only
   *  once settled, so a slow STT answer always finds its buffer. */
  isSettled(speakerId: string): boolean {
    for (const b of this.routes.values()) {
      if (b.speakerId !== speakerId) continue;
      if (b.retired) return false;
      if (b.inFlight || b.pendingFinal || this.unconfirmedSamples(b) > 0) return false;
    }
    return true;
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

  addSpeaker(speakerId: string, speakerName: string, orderGroup?: string): void {
    if (this.buffers.has(speakerId)) return;

    const now = Date.now();
    // A detached stretch of an earlier speaker under this id may still be finishing under the bare
    // id; the new buffer then takes a fresh route so neither answer lands on the other's audio.
    const routeKey = this.routes.has(speakerId) ? `${speakerId}#${++this.routeSeq}` : speakerId;
    const fresh: SpeakerBuffer = {
      speakerId,
      routeKey,
      retired: false,
      absBase: 0,
      submittedAbsEnd: 0,
      speakerName,
      chunks: [],
      chunkStartMs: [],
      totalSamples: 0,
      confirmedSamples: 0,
      lastTranscript: '',
      answerQuiet: false,
      answerSamples: 0,
      confirmCount: 0,
      lastWords: [],
      inFlight: false,
      outstanding: new Map(),
      lastAcceptedSeq: 0,
      order: ++this.orderSeq,
      orderGroup: orderGroup ?? speakerId,
      finalFailures: 0,
      gapReleased: false,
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
    };
    this.buffers.set(speakerId, fresh);
    this.routes.set(routeKey, fresh);

    this.armTimer(fresh);

    log(`[SpeakerStreams] Added ${speakerInLog(speakerName)}`);
  }

  /**
   * @param atMs Optional wall-clock time the audio was actually SPOKEN
   *             (turn start). Batch feeders (MixedAudioPipeline turns arrive
   *             seconds after speech, all at once) pass it so published
   *             segment times reflect speech time, not feed time. Live
   *             streamers omit it (feed time ≈ speech time).
   */
  /** Buffer a frame of `speakerId`'s audio. Returns the time of its first sample on the clock this
   *  lane stamps its segments with (the frame's own stamp with `callbackStampedFrames`; otherwise the
   *  window start plus the samples buffered before it, which runs behind capture time by any capture
   *  gaps since the last reset), or undefined when the frame was not buffered. */
  feedAudio(speakerId: string, audioData: Float32Array, atMs?: number): number | undefined {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return undefined;

    // Gap guard for batch feeders: turns of one speaker arrive separated by
    // other speakers' turns. Concatenating non-contiguous audio into one
    // buffer maps Whisper offsets onto a gapless timeline — the second turn's
    // words get stamped near the first turn's end instead of when they were
    // actually spoken, shuffling cross-speaker order. If the new audio is not
    // contiguous with what's buffered (>2s gap), flush the buffer first so
    // each contiguous stretch keeps a truthful time base.
    //
    // A callback-stamped feeder (Zoom per-track) is measured frame to frame on its own clock: this
    // frame's stamp against the end of the previous frame. Its stamps outrun windowStartMs +
    // buffered samples whenever capture callbacks arrive late or are lost, so the sample-count
    // comparison fired every few seconds inside one continuous turn on a starved page.
    if (atMs !== undefined && buffer.totalSamples > 0) {
      const prevEndMs = this.callbackStampedFrames && buffer.lastFedEndMs !== undefined
        ? buffer.lastFedEndMs
        : buffer.windowStartMs + (buffer.totalSamples / this.sampleRate) * 1000;
      if (atMs - prevEndMs > 2000) {
        const heldSec = this.unconfirmedSamples(buffer) / this.sampleRate;
        const covered = !!buffer.lastTranscript && this.lastTranscriptCoversBuffer(buffer);
        const detachedNow = [...this.routes.values()].filter((b) => b.retired && b.speakerId === speakerId).length;
        const outcome = covered ? 'emitting its last transcript'
          : heldSec <= 0 ? 'nothing unconfirmed'
          : detachedNow >= SpeakerStreamManager.MAX_DETACHED_PER_SPEAKER ? 'extending the window: earlier stretches still finishing'
          : buffer.inFlight ? 'finalizing it after the request in flight'
          : 'submitting it';
        log(`[SpeakerStreams] Input gap for ${speakerInLog(buffer.speakerName)}: ${((atMs - prevEndMs) / 1000).toFixed(1)}s — ` +
            `detaching ${heldSec.toFixed(1)}s of buffered audio (${outcome})`);
        if (covered) {
          this.emitSegment(buffer, buffer.lastTranscript);
          this.fullReset(buffer, 'transcribed');
        } else if (heldSec <= 0) {
          this.fullReset(buffer, 'moved');
        } else if (detachedNow < SpeakerStreamManager.MAX_DETACHED_PER_SPEAKER) {
          // Detach the buffered stretch and finish it on its own (final request now, or once the
          // request in flight answers), then continue the live buffer from empty — the new turn must
          // never append to the old stretch. Audio is never dropped because a request is in flight.
          const detached = this.detach(buffer);
          if (detached.inFlight) detached.pendingFinal = true;
          else void this.finalSubmit(detached, 'input-gap detach');
        }
        // else: back-pressure — too many stretches still finishing; keep appending to this window
        // (it is submitted whole once its request answers) rather than discarding anything.
      }
    }

    this.stats.captured += audioData.length;
    const level = rms(audioData);
    this.loudestRms = Math.max(this.loudestRms, level);
    if (level >= this.silenceRmsThreshold) {
      this.lastVoicedAtMs = Date.now();
      this.levelsOf(buffer.orderGroup).steps[levelStep(level)] += audioData.length;
    }
    // Noise floor: follows quiet frames at once, rises only slowly (speech never becomes the floor).
    const floor = this.noiseFloor.get(speakerId);
    this.noiseFloor.set(speakerId, floor === undefined ? Math.min(level, 0.003) : level < floor ? level : floor + 0.002 * (level - floor));
    // Bounded hold: a request that never answers must not grow the buffer without limit. Past the
    // cap the new frame is dropped — loudly, with the seconds lost (P18).
    if ((this.unconfirmedSamples(buffer) + audioData.length) / this.sampleRate > this.maxHeldAudioSec && (buffer.inFlight || this.finalsWait())) {
      this.stats.dropped += audioData.length;
      this.capLossSinceLog += audioData.length;
      const fromMs = atMs ?? this.bufferedEndMs(buffer);
      this.markMissing(buffer.speakerName, fromMs, fromMs + (audioData.length / this.sampleRate) * 1000, 'held-audio bound');
      const now = Date.now();
      if (now - this.lastCapLossLogMs > 5000) {
        const range = this.missing[this.missing.length - 1];
        log(`[SpeakerStreams] [AUDIO-DROPPED] ${speakerInLog(buffer.speakerName)}: ${(this.capLossSinceLog / this.sampleRate).toFixed(1)}s ` +
            `of new audio dropped — ${this.maxHeldAudioSec}s already held behind a request that has not answered ` +
            `(missing ${new Date(range.startMs).toISOString()}–${new Date(range.endMs).toISOString()}; ` +
            `total dropped ${(this.stats.dropped / this.sampleRate).toFixed(1)}s)`, 'error');
        this.lastCapLossLogMs = now;
        this.capLossSinceLog = 0;
      }
      return undefined;
    }

    // Set window start on first audio after reset — this ensures the segment's
    // start time reflects when the audio was actually spoken, not when the
    // buffer was cleared. Critical for speaker-mapper and cross-speaker order.
    if (buffer.totalSamples === 0) {
      buffer.windowStartMs = atMs ?? Date.now();
      buffer.bufferStartMs = atMs ?? Date.now();
    }

    // A stamped frame starts at its stamp; an unstamped one continues the buffered audio.
    const startMs = atMs ?? this.bufferedEndMs(buffer);
    const laneMs = this.callbackStampedFrames ? startMs
      : buffer.windowStartMs + ((buffer.totalSamples - buffer.confirmedSamples) / this.sampleRate) * 1000;
    buffer.chunkStartMs.push(startMs);
    buffer.chunks.push(audioData);
    buffer.totalSamples += audioData.length;
    if (atMs !== undefined) buffer.lastFedEndMs = atMs + (audioData.length / this.sampleRate) * 1000;
    buffer.lastAudioTimestamp = Date.now();
    buffer.idleSubmitted = false;
    if (this.tuningOf(buffer).pauseFinalMs > 0) {
      if (rms(audioData) >= this.silenceRmsThreshold) { buffer.quietSinceMs = undefined; buffer.voicedSinceFinal = true; }
      else if (buffer.quietSinceMs === undefined) buffer.quietSinceMs = atMs ?? Date.now();
    }
    return laneMs;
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
  handleTranscriptionResult(speakerId: string, transcript: string, segmentEndSec?: number, segments?: WhisperSegment[], language?: string, requestId?: number): boolean {
    // `speakerId` is the route key `onSegmentReady` handed out (the speaker id for a buffer that was
    // never detached), so a detached stretch's answer reaches that stretch, not the live buffer.
    const buffer = this.routes.get(speakerId) ?? this.buffers.get(speakerId);
    if (!buffer) return false;

    // Discard stale responses: if the buffer was reset (generation bumped)
    // while a Whisper request was in flight, this response is for audio that
    // no longer exists. Accepting it would poison lastTranscript with text
    // from a previous segment. Likewise an answer older than one already
    // accepted, or one whose window start has since moved, is dropped.
    if (this.settleRequest(buffer, requestId, true) === 'stale') { this.finalIfOwed(buffer); return false; }

    // The window's language (STT-detected, or the forced code the service echoes back). Stamped
    // now — before any emit path below — so the very confirm this result triggers carries it.
    if (language) {
      buffer.lastLanguage = this.heardLanguage = language;
      const live = this.buffers.get(buffer.speakerId);
      if (live) this.armTimer(live);
    }

    // Segmentation closed this buffer while this request was in flight: the
    // text covers the pre-trim window (may include the next segment's audio).
    // Discard it and submit the owned audio as the final window.
    if (buffer.pendingFinal) {
      buffer.pendingFinal = false;
      buffer.capCutSample = undefined;
      if (this.unconfirmedSamples(buffer) === 0) {
        this.fullReset(buffer, 'moved');
        return false;
      }
      log(`[SpeakerStreams] Final resubmit for ${speakerInLog(buffer.speakerName)} after deferred close (${(this.unconfirmedSamples(buffer) / this.sampleRate).toFixed(1)}s audio)`);
      void this.finalSubmit(buffer, 'deferred close');
      return false;
    }

    // A quiet voice's final: its own segments or nothing, and this answer confirms its audio.
    if (buffer.answerQuiet) {
      this.finishQuietWindow(buffer, segments);
      return false;
    }

    // A hard-cap request answers for the window up to its cut, not for the whole buffer.
    if (buffer.capCutSample !== undefined) {
      this.finishCappedWindow(buffer, transcript);
      return false;
    }

    if (!transcript || transcript.trim().length === 0) {
      if (buffer.idleSubmitted) {
        // The FINAL re-transcription came back empty (VAD/Whisper drift), but we
        // already showed good text as pending. Finalize THAT instead of dropping
        // the turn — the "pending then lost" loss. emitSegment self-guards.
        if (buffer.lastTranscript) this.emitLastTranscript(buffer);
        else this.markVoiceWithoutText(buffer, buffer.confirmedSamples + buffer.answerSamples);
        this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'no-speech');
      }
      return false;
    }

    const trimmed = transcript.trim();

    // Hallucination filter — drop known junk before it enters the confirmation pipeline
    if (this.junk(buffer, trimmed)) {
      log(`[SpeakerStreams] [FILTERED] Hallucination for ${speakerInLog(buffer.speakerName)}: ${trimmed.length} characters`);
      if (buffer.idleSubmitted) {
        // The FINAL submit hallucinated, but earlier pending text was clean —
        // finalize the last good text rather than losing the whole turn.
        if (buffer.lastTranscript) this.emitLastTranscript(buffer);
        else this.markVoiceWithoutText(buffer, buffer.confirmedSamples + buffer.answerSamples, trimmed);
        this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'no-speech');
      }
      return false;
    }

    // Idle/flush submit — emit immediately, this is the last chance
    if (buffer.idleSubmitted) {
      this.emitSegment(buffer, trimmed);
      this.fullReset(buffer, 'transcribed');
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
          const baseSample = buffer.confirmedSamples;
          const sentSec = buffer.answerSamples > 0 ? buffer.answerSamples / this.sampleRate : Infinity;
          // Whisper offsets count submitted samples, and can run past the last one; a callback-stamped
          // buffer maps them through each frame's stamp, every other buffer through its gapless window.
          const timeAtOffset = (sec: number): number => this.callbackStampedFrames
            ? this.captureTimeAt(buffer, baseSample + Math.floor(Math.min(sec, sentSec) * this.sampleRate))
            : baseWindowMs + Math.floor(Math.min(sec, sentSec) * 1000);
          for (let i = 0; i < confirmedSegCount; i++) {
            const seg = segments[i];
            buffer.windowStartMs = timeAtOffset(seg.start);
            const segEndMs = timeAtOffset(seg.end);
            if (!seg.text.trim() || !this.onSegmentConfirmed) continue;
            if (this.junk(buffer, seg.text.trim())) {
              log(`[SpeakerStreams] [FILTERED] Hallucination segment for ${speakerInLog(buffer.speakerName)}: ${seg.text.trim().length} characters`);
              continue;
            }
            const segmentId = `${buffer.speakerId}:${buffer.sequenceNumber}`;
            this.publishConfirmed(buffer, seg.text.trim(), buffer.windowStartMs, segEndMs, segmentId);
            this.clearStaleDraft(buffer, buffer.windowStartMs);
            buffer.sequenceNumber++;
            buffer.lastConfirmedText = seg.text.trim();
          }
          const lastConfirmedSeg = segments[confirmedSegCount - 1];
          const nextWindowMs = timeAtOffset(lastConfirmedSeg.end);
          this.advanceOffset(buffer, lastConfirmedSeg.end);
          if (!this.callbackStampedFrames) buffer.windowStartMs = nextWindowMs;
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
    buffer.lastTranscriptEndSample = buffer.submittedEndSample === undefined ? undefined
      : buffer.confirmedSamples + buffer.answerSamples;

    if (buffer.confirmCount >= this.tuningOf(buffer).confirmThreshold) {
      // CONFIRMED — emit and advance offset to Whisper's segment boundary.
      this.emitSegment(buffer, trimmed, this.answeredEnd(buffer, segmentEndSec));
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
      this.leaveUnanswered(buffer, buffer.inFlight ? 'removed while its request was still in flight'
        : 'removed with untranscribed audio');
      if (this.routes.get(buffer.routeKey) === buffer) this.routes.delete(buffer.routeKey);
    }

    this.buffers.delete(speakerId);
  }

  /** A buffer goes while it may still hold audio: its last transcript is published for the audio it heard, and
   *  the rest is recorded as missing for `reason`, unless it is silence after that text. */
  private leaveUnanswered(buffer: SpeakerBuffer, reason: string): void {
    const held = this.unconfirmedSamples(buffer);
    if (held > 0) {
      const heardTo = buffer.lastTranscript ? this.heardTo(buffer) : buffer.confirmedSamples;
      const rest = buffer.totalSamples - heardTo;
      const silent = rest < held && rms(this.windowAudio(buffer, buffer.totalSamples).subarray(held - rest)) < this.silenceRmsThreshold;
      if (buffer.lastTranscript) this.emitSegment(buffer, buffer.lastTranscript, heardTo);
      this.account(buffer, 'transcribed', held - rest);
      this.account(buffer, silent ? 'no-speech' : 'dropped', rest, reason);
    }
    // A draft still open here (no unconfirmed audio remained) is confirmed, so no completed:false dangles.
    this.finalizePendingDraft(buffer);
  }

  /** Throw away everything held of one publication-order group (a channel's turns): its audio, its unconfirmed
   *  text and confirmed text that still waits its place. An answer still on its way finds no buffer. The
   *  coverage counts the audio as dropped; no fault is logged for it. */
  forgetGroup(orderGroup: string): void {
    this.held = this.held.filter((h) => h.buffer.orderGroup !== orderGroup);
    for (const b of Array.from(this.routes.values())) {
      if (b.orderGroup !== orderGroup) continue;
      const timer = this.timers.get(b.speakerId);
      if (timer) clearInterval(timer);
      this.timers.delete(b.speakerId);
      this.timerMs.delete(b.speakerId);
      this.buffers.delete(b.speakerId);
      this.routes.delete(b.routeKey);
      this.stats.dropped += this.unconfirmedSamples(b);
    }
  }

  hasSpeaker(speakerId: string): boolean {
    return this.buffers.has(speakerId);
  }

  updateSpeakerName(speakerId: string, newName: string): boolean {
    const buffer = this.buffers.get(speakerId);
    if (!buffer || buffer.speakerName === newName) return false;
    log(`[SpeakerStreams] Updated speaker name: ${buffer.speakerName.length} → ${newName.length} characters`);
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
    return this.buffers.get(speakerId)?.windowStartMs ?? Date.now();
  }

  getLastConfirmedText(speakerId: string): string {
    return (this.routes.get(speakerId) ?? this.buffers.get(speakerId))?.lastConfirmedText ?? '';
  }

  removeAll(): void {
    for (const speakerId of Array.from(this.buffers.keys())) {
      this.removeSpeaker(speakerId);
    }
    // Detached stretches still unfinished when the lane is disposed (the final pass ran out of time):
    // each is named by its capture time range so it can be transcribed again from the stored audio.
    for (const b of Array.from(this.routes.values())) {
      const held = this.unconfirmedSamples(b);
      if (held > 0) {
        const from = new Date(b.windowStartMs).toISOString(), to = new Date(this.audioEndMs(b)).toISOString();
        log(`[SpeakerStreams] [AUDIO-UNTRANSCRIBED] ${speakerInLog(b.speakerName)} ${from}–${to} (${(held / this.sampleRate).toFixed(1)}s) ` +
            `— STT did not answer before the lane closed (${b.finalFailures} failed attempt(s))`, 'error');
      }
      this.leaveUnanswered(b, 'untranscribed when the lane closed');
    }
    this.routes.clear();
    const held = this.held; this.held = [];
    for (const h of held) h.deliver();
    if (this.sweepTimer) { clearInterval(this.sweepTimer); this.sweepTimer = undefined; }
  }

  /**
   * Flush on speaker change: emit what the window holds and reset it.
   * @param force - the turn is closing: later turns of its group wait behind it at most orderHoldMs from now
   * @param trimAtMs - segmentation boundary (audio-time ms): audio after this
   *                   belongs to the NEXT segment buffer (the pipeline re-feeds
   *                   it there) — drop it here so the same frames are never
   *                   transcribed under both segments.
   */
  async flushSpeaker(speakerId: string, force: boolean = false, trimAtMs?: number): Promise<void> {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return;
    // Closing: later turns of this group wait behind it at most orderHoldMs from now.
    if (force && buffer.detachedAtMs === undefined) { buffer.detachedAtMs = Date.now(); this.ensureSweep(); }

    if (trimAtMs !== undefined) this.trimTailAfter(buffer, trimAtMs);
    if (buffer.totalSamples === 0) {
      // No audio owned, but a pending draft may still be dangling (the live "stale pending"
      // case: a draft formed, the window was trimmed/confirmed to empty, then the turn closes).
      // Finalize it so it doesn't linger as completed:false.
      this.finalizePendingDraft(buffer);
      this.fullReset(buffer, 'moved');
      return;
    }

    const unconfirmedSec = this.unconfirmedSamples(buffer) / this.sampleRate;

    // Short audio on speaker change: submit to Whisper directly rather than
    // carry-forward. Carry-forward shifts word timestamps relative to the next
    // speaker's buffer start, which makes the speaker-mapper unable to attribute
    // carried words correctly. Direct submission preserves correct timing.

    // Have transcript — emit and reset. A callback-stamped feeder keeps feeding between requests,
    // so its last transcript can describe only the audio up to the previous request; then the
    // final submit below covers the whole window instead of the newer audio being dropped.
    if (buffer.lastTranscript && this.lastTranscriptCoversBuffer(buffer)) {
      this.emitSegment(buffer, buffer.lastTranscript);
      this.fullReset(buffer, 'transcribed');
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
        log(`[SpeakerStreams] Close while in-flight for ${speakerInLog(buffer.speakerName)} — finalize deferred to response (${unconfirmedSec.toFixed(1)}s audio held)`);
        return;
      }
      log(`[SpeakerStreams] Flush-submit for ${speakerInLog(buffer.speakerName)} (${unconfirmedSec.toFixed(1)}s audio, no transcript yet)`);
      await this.finalSubmit(buffer, 'turn close');
      return;
    }

    this.finalizePendingDraft(buffer);
    this.fullReset(buffer, 'moved');
  }

  /** Fault answer for a request (the STT call threw after its retries). A draft keeps its audio —
   *  the next submission carries it again together with what arrived since; a final or deferred
   *  final finishes with what it has and counts the rest as dropped, loudly (P18). */
  handleTranscriptionFault(routeKey: string, fault?: unknown, requestId?: number): void {
    const buffer = this.routes.get(routeKey) ?? this.buffers.get(routeKey);
    if (!buffer) return;
    if (this.settleRequest(buffer, requestId, false) === 'stale') { this.finalIfOwed(buffer); return; }
    const kind = (fault as { kind?: string } | undefined)?.kind ?? 'error';
    // Another request for this window is still owed an answer (a stall resend): it carries the same
    // audio, so this failure costs nothing yet.
    if (buffer.inFlight) {
      log(`[SpeakerStreams] [STT-FAULT] ${kind} on one of ${buffer.outstanding.size + 1} requests for ${speakerInLog(buffer.speakerName)} — another is still owed`);
      return;
    }
    if (buffer.pendingFinal) {
      buffer.pendingFinal = false;
      log(`[SpeakerStreams] [STT-FAULT] ${kind} on the draft before a deferred close for ${speakerInLog(buffer.speakerName)} — submitting the final window`);
      void this.finalSubmit(buffer, 'deferred close after fault');
      return;
    }
    if (buffer.idleSubmitted || buffer.retired) {
      // A final window that failed is KEPT and sent again later — captured audio is never given up
      // while the lane runs. A live buffer is detached first, so new audio continues beside it.
      const stretch = buffer.retired ? buffer : this.detach(buffer);
      stretch.idleSubmitted = false;
      stretch.finalFailures++;
      stretch.refused = (fault as { overloaded?: boolean } | undefined)?.overloaded === true;
      // The client already paces requests to an overloaded service, and drafts wait for this window: no backoff on top.
      const delay = stretch.refused ? this.finalRetryBaseMs
        : Math.min(this.finalRetryMaxMs, this.finalRetryBaseMs * 2 ** (stretch.finalFailures - 1));
      stretch.retryAtMs = Date.now() + delay;
      log(`[SpeakerStreams] [STT-RETRY] final window for ${speakerInLog(stretch.speakerName)} ` +
          `(${(this.unconfirmedSamples(stretch) / this.sampleRate).toFixed(1)}s) failed (${kind}, attempt ${stretch.finalFailures}) ` +
          `— kept, sending again in ${(delay / 1000).toFixed(1)}s`);
      this.ensureSweep();
      return;
    }
    // Draft (or a hard-cap window): audio stays buffered; the next tick resubmits it (merged with
    // newer audio, split into capped windows if it has outgrown one).
    buffer.capCutSample = undefined;
  }

  /** Submit the buffer's owned audio as its FINAL window. A stretch under `minFinalAudioSec` is sent
   *  only for a voice heard in it (STT answers such fragments with filtered phrases); a silent window is
   *  not sent. What is not sent finishes the window and is counted, never silently lost. */
  private async finalSubmit(buffer: SpeakerBuffer, why: string): Promise<void> {
    const held = this.unconfirmedSamples(buffer);
    if (held <= 0) { this.fullReset(buffer, 'moved'); return; }
    if (this.isShortStretch(buffer) && (this.hasText(buffer) || !this.hasVoice(this.windowAudio(buffer, buffer.totalSamples)))) {
      log(`[SpeakerStreams] [SHORT-SKIP] ${speakerInLog(buffer.speakerName)} ${(held / this.sampleRate).toFixed(1)}s final window (${why}) ` +
          `under ${this.tuningOf(buffer).minFinalAudioSec}s — not submitting (${this.hasText(buffer) ? 'it has text already' : 'no voice in it'})`);
      if (buffer.lastTranscript) this.emitLastTranscript(buffer);
      this.finalizePendingDraft(buffer);
      this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'short');
      return;
    }
    buffer.idleSubmitted = true;
    if (!(await this.submitBuffer(buffer))) {
      if (buffer.lastTranscript) this.emitLastTranscript(buffer);
      this.finalizePendingDraft(buffer);
      this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'no-speech');
    }
  }

  /** Whether the stretch is short AS A WHOLE: the sub-second tail of a longer turn (left after its
   *  confirmed prefix) is real speech with context and is sent as any other window. */
  private isShortStretch(buffer: SpeakerBuffer): boolean {
    return (buffer.absBase + buffer.totalSamples) / this.sampleRate < this.tuningOf(buffer).minFinalAudioSec;
  }

  private hasText(buffer: SpeakerBuffer): boolean {
    return !!(buffer.lastTranscript || buffer.pendingDraftText);
  }

  /** Does this window hold enough of a voice, judged by pitch and not by loudness? */
  hasVoice(pcm: Float32Array): boolean {
    return voicedSeconds(pcm, this.sampleRate, this.silenceRmsThreshold) >= Math.max(QUIET_VOICE_SEC, this.speechGateSec);
  }

  /** Move the live buffer's audio into a detached stretch that finishes on its own, and continue the
   *  live buffer from empty under a fresh route key. Nothing is copied or dropped. */
  private detach(buffer: SpeakerBuffer): SpeakerBuffer {
    const detached: SpeakerBuffer = { ...buffer, retired: true, detachedAtMs: Date.now(), gapReleased: false };
    this.routes.set(detached.routeKey, detached);
    this.fullReset(buffer, 'moved');
    buffer.routeKey = `${buffer.speakerId}#${++this.routeSeq}`;
    buffer.order = ++this.orderSeq;            // the live buffer continues AFTER the detached stretch
    this.routes.set(buffer.routeKey, buffer);
    this.ensureSweep();
    return detached;
  }

  /** Split the oldest `cut` buffered samples off as a detached stretch that is sent at once as its
   *  own final window, and continue the live buffer from the cut. Bounds every request's window while
   *  the lane is behind, and lets several such windows be transcribed at once. */
  private splitFront(buffer: SpeakerBuffer, cut: number): SpeakerBuffer {
    const startAtCut = this.callbackStampedFrames ? this.captureTimeAt(buffer, cut)
      : buffer.windowStartMs + ((cut - buffer.confirmedSamples) / this.sampleRate) * 1000;
    const chunks: Float32Array[] = [], starts: number[] = [];
    let pos = 0;
    for (let i = 0; i < buffer.chunks.length && pos < cut; i++) {
      const c = buffer.chunks[i];
      const take = Math.min(c.length, cut - pos);
      chunks.push(take === c.length ? c : c.subarray(0, take));
      starts.push(buffer.chunkStartMs[i]);
      pos += take;
    }
    const front: SpeakerBuffer = {
      ...buffer, retired: true, routeKey: `${buffer.speakerId}#${++this.routeSeq}`,
      chunks, chunkStartMs: starts, totalSamples: cut,
      submittedAbsEnd: Math.min(buffer.submittedAbsEnd, buffer.absBase + cut),
      outstanding: new Map(), inFlight: false, lastAcceptedSeq: 0, pendingFinal: false, idleSubmitted: false,
      capCutSample: undefined, lastTranscript: '', lastTranscriptEndSample: undefined, submittedEndSample: undefined,
      confirmCount: 0, lastWords: [], retryAtMs: undefined, finalFailures: 0, detachedAtMs: Date.now(), gapReleased: false,
      lastFedEndMs: startAtCut,
    };
    this.routes.set(front.routeKey, front);
    // The live buffer keeps the audio after the cut; its requests in flight described the old window.
    this.supersedeAll(buffer);
    buffer.confirmedSamples = cut;
    this.trimBuffer(buffer);
    buffer.windowStartMs = startAtCut;
    buffer.lastTranscript = '';
    buffer.lastTranscriptEndSample = undefined;
    buffer.submittedEndSample = undefined;
    buffer.capCutSample = undefined;
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.pendingDraftText = '';
    buffer.order = ++this.orderSeq;
    this.ensureSweep();
    void this.finalSubmit(front, 'backlog window');
    return front;
  }

  /** Publish a confirmed segment — or hold it while an earlier stretch of the same speaker is still
   *  being transcribed, so a speaker's words are published in the order they were spoken. */
  private junk(buffer: SpeakerBuffer, text: string): boolean {
    return isHallucination(text, { voiced: buffer.lastSubmitVoiced === true });
  }

  private publishConfirmed(buffer: SpeakerBuffer, raw: string, startMs: number, endMs: number, segmentId: string, quiet = false): void {
    const text = cleanRepeats(raw, buffer.lastConfirmedText);
    if (!text) return;
    const lang = buffer.lastLanguage;
    const deliver = () => this.onSegmentConfirmed?.(buffer.speakerId, buffer.speakerName, text, startMs, endMs, segmentId, lang, quiet);
    if (this.isBlocked(buffer)) { this.held.push({ buffer, deliver }); return; }
    deliver();
  }

  private isBlocked(buffer: SpeakerBuffer): boolean {
    for (const r of this.routes.values()) {
      if (r === buffer || r.orderGroup !== buffer.orderGroup || r.order >= buffer.order || r.gapReleased) continue;
      // An earlier turn's live buffer counts too once it is closing (its final is owed).
      if (r.inFlight || r.retryAtMs !== undefined || r.pendingFinal || this.unconfirmedSamples(r) > 0) return true;
    }
    return false;
  }

  /** Deliver every held segment no longer waiting on an earlier stretch, in the order it was held. */
  private flushHeld(): void {
    if (!this.held.length) return;
    const keep: { buffer: SpeakerBuffer; deliver: () => void }[] = [];
    const blockedSpeakers = new Set<string>();
    // Timeline order within a group: an earlier stretch's held segments go before a later one's.
    const ordered = this.held.map((h, i) => ({ h, i })).sort((a, b) => (a.h.buffer.order - b.h.buffer.order) || (a.i - b.i)).map((x) => x.h);
    for (const h of ordered) {
      // Once one segment of a speaker stays held, every later one of that speaker stays too.
      if (blockedSpeakers.has(h.buffer.orderGroup) || this.isBlocked(h.buffer)) { blockedSpeakers.add(h.buffer.orderGroup); keep.push(h); }
      else h.deliver();
    }
    this.held = keep;
  }

  private ensureSweep(): void {
    if (this.sweepTimer) return;
    this.sweepTimer = setInterval(() => this.sweep(), Math.max(50, this.tuning.submitInterval * 1000));
    (this.sweepTimer as { unref?: () => void }).unref?.();
  }

  /** The detached stretches' tick: a stalled request is sent again, a failed window is retried when
   *  its backoff is up, and later speech stops waiting behind a stretch that has taken too long. */
  private sweep(): void {
    const now = Date.now();
    let released = false;
    for (const r of Array.from(this.routes.values())) {
      if (!r.gapReleased && r.detachedAtMs !== undefined && now - r.detachedAtMs > this.orderHoldMs) {
        r.gapReleased = true;
        released = true;
        log(`[SpeakerStreams] [TRANSCRIPT-GAP] ${speakerInLog(r.speakerName)} ${new Date(r.windowStartMs).toISOString()} ` +
            `(${(this.unconfirmedSamples(r) / this.sampleRate).toFixed(1)}s) still transcribing after ${(this.orderHoldMs / 1000).toFixed(0)}s — ` +
            `later speech publishes ahead of it; it fills in when it lands`);
      }
      if (!r.retired) continue;
      this.finalIfOwed(r);
      if (r.inFlight) this.resendIfStalled(r);
      else if (r.retryAtMs !== undefined && now >= r.retryAtMs) {
        r.retryAtMs = undefined;
        void this.finalSubmit(r, `retry ${r.finalFailures}`);
      }
    }
    if (released) this.flushHeld();
  }

  /** Count `samples` of a buffer's audio into one outcome bucket; a loss is logged loudly. */
  private account(buffer: SpeakerBuffer, outcome: Outcome, samples: number, reason?: string): void {
    if (samples <= 0 || outcome === 'moved') return;
    if (outcome === 'transcribed') this.stats.transcribed += samples;
    else if (outcome === 'no-speech') this.stats.noSpeech += samples;
    else if (outcome === 'short') this.stats.short += samples;
    else {
      this.stats.dropped += samples;
      const endMs = buffer.totalSamples > 0 ? this.audioEndMs(buffer) : buffer.windowStartMs + (samples / this.sampleRate) * 1000;
      this.markMissing(buffer.speakerName, endMs - (samples / this.sampleRate) * 1000, endMs, reason ?? 'unspecified');
      log(`[SpeakerStreams] [AUDIO-DROPPED] ${speakerInLog(buffer.speakerName)}: ${(samples / this.sampleRate).toFixed(1)}s lost — ` +
          `${reason ?? 'unspecified'} (total dropped ${(this.stats.dropped / this.sampleRate).toFixed(1)}s)`, 'error');
    }
  }

  /** What the speech client cut from the answer to `requestId` as placed over silence, by the cut segments'
   *  times (seconds from the start of the audio sent). Call it before `handleTranscriptionResult` with the
   *  same request. Only a final's answer counts (a draft's cut tail may still get text in the final): each
   *  second of the lane's audio once, and, when the answer still holds text, a cut span with a voice of a
   *  second or more is recorded as missing. A stale answer is not counted. */
  noteOverSilence(routeKey: string, requestId: number, spans: { start: number; end: number }[], textLeft: boolean): void {
    const buffer = this.routes.get(routeKey) ?? this.buffers.get(routeKey);
    const req = buffer?.outstanding.get(requestId);
    if (!buffer || !req || !spans.length || req.superseded || req.generation < buffer.generation
      || req.baseAbs !== buffer.absBase + buffer.confirmedSamples) return;
    const final = (buffer.idleSubmitted || buffer.capCutSample !== undefined || req.quietVoiceOnly) && !buffer.pendingFinal;
    if (!final) return;
    // An empty final over a standing draft publishes the draft: that audio got text, so nothing is counted as cut.
    if (!textLeft && buffer.idleSubmitted && buffer.capCutSample === undefined && buffer.lastTranscript) return;
    buffer.overSilenceSeq = requestId;
    const sent = Math.min(Math.round(req.audioSec * this.sampleRate), this.unconfirmedSamples(buffer));
    const counted = buffer.overSilenceCounted ?? [];
    for (const span of spans) {
      const a = Math.max(0, Math.floor(span.start * this.sampleRate)), b = Math.min(sent, Math.ceil(span.end * this.sampleRate));
      if (!(b > a)) continue;
      const from = req.baseAbs + a, to = req.baseAbs + b;
      const seen = counted.reduce((n, [x, y]) => n + Math.max(0, Math.min(to, y) - Math.max(from, x)), 0);
      this.levelsOf(buffer.orderGroup).overSilence += Math.max(0, to - from - seen);
      counted.push([from, to]);
      if (textLeft) this.markVoiceInRange(buffer, buffer.confirmedSamples + a, buffer.confirmedSamples + b, VOICE_TEXT_OVER_SILENCE);
    }
    buffer.overSilenceCounted = counted.length > 64 ? counted.slice(-64) : counted;
  }

  /** A final was answered for the audio from `confirmedSamples` to `end` and none of its text is published.
   *  An answer that only marks music says what was heard: no voice is claimed for it. */
  private markVoiceWithoutText(buffer: SpeakerBuffer, end: number, answer = ''): void {
    if (isMusicMarker(answer)) return;
    const cut = buffer.overSilenceSeq !== undefined && buffer.overSilenceSeq === buffer.lastAcceptedSeq;
    this.markVoiceInRange(buffer, buffer.confirmedSamples, end, cut ? VOICE_TEXT_OVER_SILENCE : VOICE_WITHOUT_TEXT);
  }

  /** Record buffered samples [from, to) as missing for `reason` when they hold a voice of a second or more. It
   *  asks for nothing again and changes no text: a reader can tell this audio from audio never sent. */
  private markVoiceInRange(buffer: SpeakerBuffer, from: number, to: number, reason: string): void {
    const end = Math.min(to, buffer.totalSamples);
    if (!(end > from) || from < buffer.confirmedSamples) return;
    const voiced = voicedSeconds(this.windowAudio(buffer, end).subarray(from - buffer.confirmedSamples), this.sampleRate, this.silenceRmsThreshold);
    if (voiced < VOICE_WITHOUT_TEXT_SEC) return;
    const at = (sample: number) => this.callbackStampedFrames ? this.captureTimeAt(buffer, sample)
      : buffer.windowStartMs + ((sample - buffer.confirmedSamples) / this.sampleRate) * 1000;
    this.markMissing(buffer.speakerName, at(from), at(end), reason);
    log(`[SpeakerStreams] [VOICE-NO-TEXT] ${speakerInLog(buffer.speakerName)}: ${((end - from) / this.sampleRate).toFixed(1)}s with ` +
        `${voiced.toFixed(1)}s of voice — ${reason}`, 'error');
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
    if (text !== buffer.lastConfirmedText && this.onSegmentConfirmed && !this.junk(buffer, text)) {
      const endMs = buffer.totalSamples > 0 ? this.audioEndMs(buffer) : startMs;
      this.publishConfirmed(buffer, text, startMs, endMs, `${buffer.speakerId}:${buffer.sequenceNumber}`);
      buffer.sequenceNumber++;
      buffer.lastConfirmedText = text;
    } else if (this.onSegmentPending) {
      // The text already went out confirmed (or is junk) — just CLEAR the dangling draft row
      // so no completed:false survives. Empty string ⇒ consumer drops the draft.
      this.onSegmentPending(buffer.speakerId, buffer.speakerName, '', startMs);
    }
  }

  private syncInFlight(buffer: SpeakerBuffer): void {
    let live = false;
    for (const r of buffer.outstanding.values()) if (!r.superseded) { live = true; break; }
    buffer.inFlight = live;
  }

  /** A close deferred to an answer (pendingFinal) whose requests all came back stale or failed would
   *  otherwise wait forever: send the final window now. */
  private finalIfOwed(buffer: SpeakerBuffer): void {
    if (!buffer.pendingFinal || buffer.inFlight) return;
    buffer.pendingFinal = false;
    buffer.capCutSample = undefined;
    void this.finalSubmit(buffer, 'deferred close, no current answer');
  }

  private supersedeAll(buffer: SpeakerBuffer): void {
    for (const r of buffer.outstanding.values()) r.superseded = true;
    buffer.inFlight = false;
  }

  /** Take one answered (or failed) request off the buffer and say whether its answer may be used.
   *  `requestId` absent is the single-request caller: the newest owed request answered. */
  private settleRequest(buffer: SpeakerBuffer, requestId: number | undefined, answered: boolean): 'ok' | 'stale' {
    let id = requestId;
    if (id === undefined) for (const r of buffer.outstanding.keys()) if (id === undefined || r > id) id = r;
    const req = id === undefined ? undefined : buffer.outstanding.get(id);
    if (!req) {
      if (requestId !== undefined) return 'stale';   // superseded by a reset, then forgotten
      // Nothing recorded (a caller driving the manager by hand): the generation guard alone.
      buffer.answerQuiet = false;
      buffer.answerSamples = this.unconfirmedSamples(buffer);
      this.syncInFlight(buffer);
      const submitGen = buffer.submitGeneration;
      return submitGen !== undefined && submitGen < buffer.generation ? 'stale' : 'ok';
    }
    buffer.outstanding.delete(req.seq);
    const stale = req.superseded || req.generation < buffer.generation || req.seq < buffer.lastAcceptedSeq
      || req.baseAbs !== buffer.absBase + buffer.confirmedSamples;
    if (!stale && answered) {
      buffer.lastAcceptedSeq = req.seq;
      buffer.answerQuiet = req.quietVoiceOnly;
      buffer.answerSamples = Math.round(req.audioSec * this.sampleRate);
      for (const r of buffer.outstanding.values()) if (r.seq < req.seq) r.superseded = true;
    }
    this.syncInFlight(buffer);
    return stale ? 'stale' : 'ok';
  }

  /** The newest owed request has outlived max(sttStallMinMs, sttStallFactor × its audio): send the
   *  buffer's window again beside it (bounded by maxInFlightPerSpeaker). Whichever answer is newest
   *  and still matches the window is used; the slow one is dropped when it lands. */
  private resendIfStalled(buffer: SpeakerBuffer): void {
    if (buffer.outstanding.size >= this.maxInFlight) return;
    // The client is holding requests (the STT said it is overloaded): a duplicate would only join
    // the queue and add load the moment it reopens. The held request is not stalled, it is waiting.
    if (this.sttPressure?.backingOff()) return;
    // At most ONE duplicate owed per stream: a second one never helps a slow STT, it only loads it.
    for (const r of buffer.outstanding.values()) if (r.duplicate) return;
    let newest: PendingRequest | undefined;
    for (const r of buffer.outstanding.values()) if (!r.superseded && (!newest || r.seq > newest.seq)) newest = r;
    if (!newest) return;
    const age = Date.now() - Math.max(newest.sentAtMs, this.sttPressure?.lastBackoffEndMs() ?? 0);
    const stallMs = Math.max(this.sttStallMinMs, this.sttStallFactor * newest.audioSec * 1000);
    if (age < stallMs) return;
    const what = buffer.pendingFinal ? 'its final window' : buffer.idleSubmitted ? 'the final window again'
      : buffer.capCutSample !== undefined ? 'the capped window again' : 'the current window';
    log(`[SpeakerStreams] [STT-STALLED] request ${newest.seq} for ${speakerInLog(buffer.speakerName)} ` +
        `(${newest.audioSec.toFixed(1)}s audio) unanswered after ${(age / 1000).toFixed(1)}s — sending ${what} beside it`);
    // The submit below records its request synchronously, so the mark is consumed by it alone.
    buffer.markNextDuplicate = true;
    try {
      if (buffer.pendingFinal) {
        buffer.pendingFinal = false;
        buffer.capCutSample = undefined;
        this.supersedeAll(buffer);
        void this.finalSubmit(buffer, 'stalled request');
        return;
      }
      if (buffer.capCutSample !== undefined) { void this.submitBuffer(buffer, buffer.capCutSample); return; }
      void this.submitBuffer(buffer);
    } finally {
      buffer.markNextDuplicate = false;
    }
  }

  /** Does this window hold at least speechGateSec of audio clearly above the speaker's noise floor? */
  private hasSpeech(speakerId: string, pcm: Float32Array): boolean {
    if (this.speechGateSec <= 0) return true;
    const floor = this.noiseFloor.get(speakerId) ?? 0;
    // The bar never rises above 0.02 RMS: anything that loud is sent, so a long steady voice or tone
    // (no dips for the floor to follow) is never mistaken for room noise.
    const bar = Math.max(this.silenceRmsThreshold, Math.min(4 * floor, 0.02));
    const step = 512;
    let voiced = 0;
    for (let i = 0; i + step <= pcm.length; i += step) if (rms(pcm.subarray(i, i + step)) >= bar) voiced += step;
    return voiced / this.sampleRate >= this.speechGateSec;
  }

  private unconfirmedSamples(buffer: SpeakerBuffer): number {
    return buffer.totalSamples - buffer.confirmedSamples;
  }

  private async trySubmit(speakerId: string): Promise<void> {
    const buffer = this.buffers.get(speakerId);
    if (!buffer) return;
    const tuning = this.tuningOf(buffer);
    // End of utterance: quiet for pauseFinalMs after speech → send what was said once, as a final.
    if (tuning.pauseFinalMs > 0 && buffer.voicedSinceFinal && buffer.quietSinceMs !== undefined && !buffer.idleSubmitted
        && (buffer.lastFedEndMs ?? Date.now()) - buffer.quietSinceMs >= tuning.pauseFinalMs
        && this.unconfirmedSamples(buffer) >= tuning.minFinalAudioSec * this.sampleRate) {
      const detachedNow = [...this.routes.values()].filter((b) => b.retired && b.speakerId === speakerId).length;
      if (detachedNow < SpeakerStreamManager.MAX_DETACHED_PER_SPEAKER) {
        buffer.voicedSinceFinal = false;
        const detached = this.detach(buffer);
        if (detached.inFlight) detached.pendingFinal = true;
        else void this.finalSubmit(detached, 'end of utterance');
        return;
      }
    }
    // Behind: the audio waiting has outgrown one request's window (a request is in flight, or a long
    // one just answered). Split the oldest window off and send it on its own, so no request carries
    // more than maxBufferDuration and several windows are transcribed at once.
    const cap = Math.floor(tuning.maxBufferDuration * this.sampleRate);
    // At the cap with nothing in flight the hard-cap path below cuts the window (its tests pin that);
    // past cap + 4 s, or behind a request in flight, the oldest window is split off here instead.
    while (this.unconfirmedSamples(buffer) > cap && !buffer.idleSubmitted && !buffer.pendingFinal && buffer.capCutSample === undefined
        && (buffer.inFlight || this.unconfirmedSamples(buffer) > cap + 4 * this.sampleRate)) {
      const detachedNow = [...this.routes.values()].filter((b) => b.retired && b.speakerId === speakerId).length;
      if (detachedNow >= SpeakerStreamManager.MAX_DETACHED_PER_SPEAKER) break;
      if (buffer.confirmedSamples > 0) this.trimBuffer(buffer);
      const cut = this.quietCutBetween(buffer, Math.max(Math.floor(cap / 2), cap - 4 * this.sampleRate), cap);
      log(`[SpeakerStreams] [BACKLOG] ${speakerInLog(buffer.speakerName)} ${(this.unconfirmedSamples(buffer) / this.sampleRate).toFixed(1)}s waiting — ` +
          `sending the oldest ${(cut / this.sampleRate).toFixed(1)}s as its own window`);
      this.splitFront(buffer, cut);
    }
    this.finalIfOwed(buffer);
    if (buffer.inFlight) {
      this.resendIfStalled(buffer);
      // Pipelined drafts: a newer window goes out beside the one in flight when audio has grown.
      if (this.pipelineDrafts && !this.sttPressure?.backingOff() && !this.finalsWait() && !buffer.idleSubmitted && !buffer.pendingFinal && buffer.capCutSample === undefined
          && buffer.outstanding.size < this.maxInFlight && (buffer.submittedEndSample ?? 0) < buffer.totalSamples
          && this.unconfirmedSamples(buffer) / this.sampleRate >= tuning.minAudioDuration
          && this.unconfirmedSamples(buffer) <= cap) {
        await this.submitBuffer(buffer);
      }
      return;
    }

    const unconfirmedSec = this.unconfirmedSamples(buffer) / this.sampleRate;
    const totalSec = buffer.totalSamples / this.sampleRate;
    const idleMs = Date.now() - buffer.lastAudioTimestamp;

    // Idle timeout
    if (idleMs > tuning.idleTimeoutSec * 1000 && this.unconfirmedSamples(buffer) > 0) {
      if (!buffer.idleSubmitted) {
        log(`[SpeakerStreams] Idle submit for ${speakerInLog(buffer.speakerName)} (${(idleMs/1000).toFixed(1)}s idle, final submission)`);
        await this.finalSubmit(buffer, 'idle');
        return;
      }
      if (!buffer.inFlight) {
        if (buffer.lastTranscript) this.emitLastTranscript(buffer);
        log(`[SpeakerStreams] Idle cleanup for ${speakerInLog(buffer.speakerName)} (${(idleMs/1000).toFixed(1)}s idle)`);
        this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'no-speech');
        return;
      }
      return;
    }

    // Finished windows go first: this audio stays buffered, and leaves as one itself (a pause, the turn's end,
    // or the split above).
    if (this.finalsWait()) return;

    // Buffer too large — force-flush or trim
    if (totalSec > tuning.maxBufferDuration) {
      if (buffer.confirmedSamples === 0) {
        // A callback-stamped feeder finalizes the capped window from its own request, cut at the
        // quietest frame of its last 4 s, and keeps the audio after the cut. The force-flush below
        // emits a transcript that misses the audio fed since the last request, then drops it.
        // Every other feeder whose last transcript does NOT cover the buffer takes the same cut: the
        // force-flush below would publish stale text and drop everything fed since (with a slow STT
        // that is most of the window).
        const stale = !(buffer.lastTranscript && this.lastTranscriptCoversBuffer(buffer));
        if (this.callbackStampedFrames || stale) {
          const cut = this.quietCutSample(buffer, 4);
          buffer.capCutSample = cut;
          log(`[SpeakerStreams] Hard cap final-submit for ${speakerInLog(buffer.speakerName)} (${totalSec.toFixed(1)}s buffered, ` +
              `${(cut / this.sampleRate).toFixed(1)}s finalized at its quietest frame)`);
          if (await this.submitBuffer(buffer, cut)) return;
          buffer.capCutSample = undefined;
          // The capped window holds no speech: finish just that window as silence and keep everything
          // after the cut (resetting the whole buffer here dropped the speech that followed it).
          if (cut > buffer.confirmedSamples && cut < buffer.totalSamples) {
            this.account(buffer, 'no-speech', cut - buffer.confirmedSamples);
            const startAtCut = this.callbackStampedFrames ? this.captureTimeAt(buffer, cut)
              : buffer.windowStartMs + ((cut - buffer.confirmedSamples) / this.sampleRate) * 1000;
            buffer.confirmedSamples = cut;
            this.trimBuffer(buffer);
            buffer.windowStartMs = startAtCut;
            return;
          }
        }
        // Nothing confirmed — confirmation never triggered. Force-flush whatever
        // transcript we have to prevent monolith segments (e.g. 120s+ buffer).
        if (buffer.lastTranscript) {
          log(`[SpeakerStreams] Hard cap force-flush for ${speakerInLog(buffer.speakerName)} (${totalSec.toFixed(1)}s > ${tuning.maxBufferDuration}s, no confirmation)`);
          this.emitLastTranscript(buffer);
        }
        this.fullReset(buffer, buffer.lastTranscript ? 'transcribed' : 'no-speech');
        return;
      }
      this.trimBuffer(buffer);
    }

    // Submit if enough unconfirmed audio
    if (unconfirmedSec >= tuning.minAudioDuration) {
      await this.submitBuffer(buffer);
    }
  }

  /** The unconfirmed audio up to buffered sample `end`, in one piece. */
  private windowAudio(buffer: SpeakerBuffer, end: number): Float32Array {
    const unconfirmed = end - buffer.confirmedSamples;
    const combined = new Float32Array(unconfirmed);
    let dstOffset = 0;
    let samplesToSkip = buffer.confirmedSamples;

    for (const chunk of buffer.chunks) {
      if (dstOffset >= unconfirmed) break;
      if (samplesToSkip >= chunk.length) {
        samplesToSkip -= chunk.length;
        continue;
      }
      const start = samplesToSkip;
      samplesToSkip = 0;
      const toCopy = Math.min(chunk.length - start, unconfirmed - dstOffset);
      combined.set(chunk.subarray(start, start + toCopy), dstOffset);
      dstOffset += toCopy;
    }
    return combined;
  }

  /**
   * Submit only the UNCONFIRMED portion of the buffer to Whisper.
   * Audio before confirmedSamples has already been transcribed and emitted.
   * Near-silent windows (RMS < silenceRmsThreshold) are NOT submitted — silence yields
   * hallucinated boilerplate, so it never reaches Whisper.
   */
  private async submitBuffer(buffer: SpeakerBuffer, endSample?: number): Promise<boolean> {
    const end = Math.min(endSample ?? buffer.totalSamples, buffer.totalSamples);
    const unconfirmed = end - buffer.confirmedSamples;
    if (unconfirmed <= 0 || !this.onSegmentReady) return false;

    // Build audio from confirmedSamples up to `end` (the whole buffer unless a cut is given)
    const combined = this.windowAudio(buffer, end);

    // Near-silent guard. faster-whisper emits "YouTube-outro" boilerplate on silence
    // (ご視聴… / Abone… / "thanks for watching"), which then rides a phantom speaker with
    // out-of-order timestamps. Skip the submission (never set inFlight): the buffer stays, so a
    // later louder window submits normally, and the idle path (trySubmit) still emits any earlier
    // lastTranscript and resets. The phrase-list filter remains the language-agnostic backstop.
    // A short stretch goes out on the same terms, however loud it is (see `minFinalAudioSec`).
    const short = buffer.idleSubmitted && this.isShortStretch(buffer);
    const quietVoiceOnly = short || rms(combined) < this.silenceRmsThreshold || !this.hasSpeech(buffer.speakerId, combined);
    // A quiet voice goes out only in a final, and only when none of the window has text yet: a window
    // with drafts keeps them, as before, and no quiet text is ever compared with or replaces another.
    const final = buffer.idleSubmitted || endSample !== undefined;
    const quietSent = quietVoiceOnly && (this.quietVoice || short) && final && !this.hasText(buffer) && this.hasVoice(combined);
    // Held for its final, not skipped: the final sends it, or logs the skip and its level below.
    if (quietVoiceOnly && this.quietVoice && !final) return false;
    if (quietVoiceOnly && !quietSent) {
      this.loudestSkippedRms = Math.max(this.loudestSkippedRms, rms(combined));
      log(`[SpeakerStreams] [SILENT-SKIP] ${speakerInLog(buffer.speakerName)} ${(unconfirmed / this.sampleRate).toFixed(1)}s window ` +
          `below RMS ${this.silenceRmsThreshold} — not submitting (no hallucination surface)`);
      return false;
    }

    buffer.submittedEndSample = end;
    buffer.lastSubmitVoiced = rms(combined) >= VOICED_RMS;
    // A final (turn close, idle, deferred close) or a hard-cap window replaces every earlier request for
    // another window: their answers describe audio this one finishes. One for the same window stays owed,
    // and the first answer of the two is used.
    const baseAbs = buffer.absBase + buffer.confirmedSamples, audioSec = unconfirmed / this.sampleRate;
    if (buffer.idleSubmitted || endSample !== undefined) {
      for (const r of buffer.outstanding.values()) if (r.baseAbs !== baseAbs || r.audioSec !== audioSec) r.superseded = true;
    }
    const seq = ++this.requestSeq;
    buffer.outstanding.set(seq, {
      seq, generation: buffer.generation, baseAbs,
      sentAtMs: Date.now(), audioSec, superseded: false,
      duplicate: buffer.markNextDuplicate === true, quietVoiceOnly,
    });
    buffer.markNextDuplicate = false;
    buffer.inFlight = true;
    buffer.submitGeneration = buffer.generation;
    // Coverage: each sample counts as submitted once, however many sliding-window requests carry it.
    const absStart = buffer.absBase + buffer.confirmedSamples, absEnd = buffer.absBase + end;
    if (absEnd > Math.max(buffer.submittedAbsEnd, absStart)) {
      this.stats.submitted += absEnd - Math.max(buffer.submittedAbsEnd, absStart);
      buffer.submittedAbsEnd = absEnd;
    }

    try {
      this.onSegmentReady(buffer.routeKey, buffer.speakerName, combined, seq, quietVoiceOnly);
    } catch (err: any) {
      buffer.outstanding.delete(seq);
      this.syncInFlight(buffer);
      // P18: surface the transcription submit failure with its typed kind — do not swallow it.
      log(`[SpeakerStreams] [STT-FAULT] ${err?.kind ?? 'error'} submitting for ` +
          `${speakerInLog(buffer.speakerName)}: ${String(err?.message ?? err)}`);
    }
    return true;
  }

  /** Buffered-sample index up to which the answer being handled confirms audio: its last segment's end,
   *  or the end of the audio its request carried when it marks none or one past that. Audio fed since the
   *  request went out was heard by nobody. */
  private answeredEnd(buffer: SpeakerBuffer, segmentEndSec?: number): number {
    const sent = segmentEndSec === undefined ? buffer.answerSamples
      : Math.min(Math.floor(segmentEndSec * this.sampleRate), buffer.answerSamples);
    return Math.min(buffer.confirmedSamples + sent, buffer.totalSamples);
  }

  /**
   * Emit a confirmed segment. Does NOT reset the buffer — just publishes.
   *
   * @param endSample - buffered-sample index the text ends at when the buffer goes on after it. Without
   *                    it the text closes the buffer and ends where the buffered audio does.
   */
  private emitSegment(buffer: SpeakerBuffer, text: string, endSample?: number): void {
    if (!text || !this.onSegmentConfirmed) return;
    if (this.junk(buffer, text)) {
      log(`[SpeakerStreams] [FILTERED] Hallucination in emit for ${speakerInLog(buffer.speakerName)}: ${text.length} characters`);
      return;
    }
    // Dedup: don't re-emit the same text that was just confirmed (acoustic echo / residual audio)
    if (text === buffer.lastConfirmedText) {
      log(`[SpeakerStreams] Dedup skip for ${speakerInLog(buffer.speakerName)}: ${text.length} characters (same as last confirmed)`);
      // The text is already confirmed, but a pending draft of it may still be dangling under a
      // DIFFERENT id — clear it so no completed:false lingers (the stale-pending bug's dedup case).
      this.clearStaleDraft(buffer, buffer.windowStartMs);
      return;
    }
    // Audio-time end via the buffer's gapless timeline — NOT Date.now(),
    // which is submit/commit ARRIVAL time and overstates the span by the
    // whole commit lag (segments then visually overlap their successors).
    const endMs = buffer.totalSamples <= 0 ? Date.now()
      : endSample === undefined || endSample >= buffer.totalSamples ? this.audioEndMs(buffer)
      // Just past the text's last sample: the next one may be stamped a capture gap later.
      : this.callbackStampedFrames ? this.captureTimeAt(buffer, endSample - 1) + 1000 / this.sampleRate
      : buffer.windowStartMs + ((endSample - buffer.confirmedSamples) / this.sampleRate) * 1000;
    const segmentId = `${buffer.speakerId}:${buffer.sequenceNumber}`;
    this.publishConfirmed(buffer, text, buffer.windowStartMs, endMs, segmentId);
    buffer.sequenceNumber++;
    buffer.lastConfirmedText = text;
    // This confirmed segment supersedes the outstanding pending draft. If it went out under a
    // DIFFERENT id than the draft (windowStartMs advanced), the consumer's upsert-by-id won't
    // replace the draft — clear the stale draft row explicitly so it can't dangle as completed:false.
    this.clearStaleDraft(buffer, buffer.windowStartMs);
  }

  /** The window closes with no better text than its last transcript: publish that for the audio it heard. A
   *  voice after that audio got no text and is recorded as missing. */
  private emitLastTranscript(buffer: SpeakerBuffer): void {
    const heardTo = this.heardTo(buffer);
    this.emitSegment(buffer, buffer.lastTranscript, heardTo);
    this.markVoiceInRange(buffer, heardTo, buffer.totalSamples, VOICE_WITHOUT_TEXT);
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
   *                        submitted audio start). If undefined, everything that
   *                        was submitted is confirmed (loses boundary context).
   */
  private advanceOffset(buffer: SpeakerBuffer, segmentEndSec?: number): void {
    // Audio past the boundary stays unconfirmed — it may contain real speech. It will accumulate
    // with new audio until long enough for the next submission.
    const end = this.answeredEnd(buffer, segmentEndSec);
    this.account(buffer, 'transcribed', end - buffer.confirmedSamples);
    buffer.confirmedSamples = end;

    // The retained audio starts exactly after the samples removed, independent
    // of when STT finished. Clamp to actual buffered audio, including on fallback.
    const advancedMs = (buffer.confirmedSamples / this.sampleRate) * 1000;
    const retainedStartMs = this.callbackStampedFrames ? this.captureTimeAt(buffer, buffer.confirmedSamples) : 0;
    this.trimBuffer(buffer);

    // Every request still in flight was cut from the old window start: none of their answers can be
    // used, so they stop counting as in flight (pipelined drafts continue from the new start).
    this.supersedeAll(buffer);
    // Reset confirmation state for the next segment window
    buffer.lastTranscript = '';
    buffer.lastTranscriptEndSample = undefined;
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    if (this.callbackStampedFrames) buffer.windowStartMs = retainedStartMs;
    else buffer.windowStartMs += advancedMs;
    // The window moved on; the prior pending draft (under the OLD windowStartMs) is superseded.
    // Drop the in-memory tracking so a later turn-close finalize can't re-emit this stale window's
    // text. We don't clear the consumer's draft row here (mid-stream) to avoid a live-edge flicker —
    // the next submission republishes the forming draft under the new id, and turn-close finalizes it.
    buffer.pendingDraftText = '';

    log(`[SpeakerStreams] Offset advanced for ${speakerInLog(buffer.speakerName)} (confirmed=${buffer.confirmedSamples}, total=${buffer.totalSamples}, trimmed to ${buffer.chunks.length} chunks)`);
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
    const keep = this.callbackStampedFrames
      ? this.sampleCapturedAt(buffer, tMs)
      : Math.floor(((tMs - buffer.windowStartMs) / 1000) * this.sampleRate);
    if (keep >= buffer.totalSamples) return;
    if (keep <= 0) {
      // Boundary predates this window (offset drift or stale commit) — an
      // over-trim would discard real speech; keeping it only risks one
      // duplicated segment. Keep.
      log(`[SpeakerStreams] trimTailAfter skipped for ${speakerInLog(buffer.speakerName)}: boundary ${tMs} <= windowStart ${buffer.windowStartMs}`);
      return;
    }
    let excess = buffer.totalSamples - keep;
    const droppedSec = excess / this.sampleRate;
    this.stats.captured -= excess;   // re-fed to the next segment buffer by the caller: not lost, not ours
    while (excess > 0 && buffer.chunks.length > 0) {
      const last = buffer.chunks[buffer.chunks.length - 1];
      if (last.length <= excess) {
        excess -= last.length;
        buffer.chunks.pop();
        buffer.chunkStartMs.pop();
      } else {
        buffer.chunks[buffer.chunks.length - 1] = last.subarray(0, last.length - excess);
        excess = 0;
      }
    }
    buffer.totalSamples = keep;
    if (buffer.confirmedSamples > keep) buffer.confirmedSamples = keep;
    if (buffer.submittedEndSample !== undefined && buffer.submittedEndSample > keep) buffer.submittedEndSample = keep;
    buffer.lastTranscript = '';
    buffer.lastTranscriptEndSample = undefined;
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    log(`[SpeakerStreams] Boundary trim for ${speakerInLog(buffer.speakerName)}: dropped ${droppedSec.toFixed(2)}s past segmentation boundary`);
  }

  /**
   * Trim confirmed audio chunks from the front of the buffer.
   * Keeps all unconfirmed audio intact.
   */
  private trimBuffer(buffer: SpeakerBuffer): void {
    if (buffer.confirmedSamples === 0) return;

    let samplesToTrim = buffer.confirmedSamples;
    const newChunks: Float32Array[] = [];
    const newStartMs: number[] = [];

    buffer.chunks.forEach((chunk, i) => {
      if (samplesToTrim >= chunk.length) {
        samplesToTrim -= chunk.length;
        return;
      }
      if (samplesToTrim > 0) {
        // Partial chunk — keep the tail
        newChunks.push(chunk.subarray(samplesToTrim));
        newStartMs.push(buffer.chunkStartMs[i] + (samplesToTrim / this.sampleRate) * 1000);
        samplesToTrim = 0;
      } else {
        newChunks.push(chunk);
        newStartMs.push(buffer.chunkStartMs[i]);
      }
    });

    buffer.chunks = newChunks;
    buffer.chunkStartMs = newStartMs;
    buffer.absBase += buffer.confirmedSamples;
    buffer.totalSamples -= buffer.confirmedSamples;
    // Sample indices shift with the trim; keep the request coverage marks on the same index base.
    if (buffer.submittedEndSample !== undefined) buffer.submittedEndSample = Math.max(0, buffer.submittedEndSample - buffer.confirmedSamples);
    if (buffer.lastTranscriptEndSample !== undefined) buffer.lastTranscriptEndSample = Math.max(0, buffer.lastTranscriptEndSample - buffer.confirmedSamples);
    buffer.confirmedSamples = 0;
  }

  /** Whether `lastTranscript` describes every buffered sample (within half a second). Every feeder
   *  asks: with a slow STT, a turn keeps receiving audio for many seconds after the request whose text
   *  is `lastTranscript`, and publishing that text at a close dropped all of it. */
  private lastTranscriptCoversBuffer(buffer: SpeakerBuffer): boolean {
    if (buffer.lastTranscriptEndSample === undefined) return true;
    const slack = this.callbackStampedFrames ? 0 : Math.floor(this.sampleRate / 2);
    return buffer.lastTranscriptEndSample + slack >= buffer.totalSamples;
  }

  /** Buffered-sample index up to which `lastTranscript` heard the audio. */
  private heardTo(buffer: SpeakerBuffer): number {
    return this.lastTranscriptCoversBuffer(buffer) ? buffer.totalSamples
      : Math.max(buffer.confirmedSamples, buffer.lastTranscriptEndSample ?? buffer.totalSamples);
  }

  /** End (ms) of the buffered audio: from the last frame's own stamp for a callback-stamped feeder,
   *  from the gapless window for every other feeder. */
  private audioEndMs(buffer: SpeakerBuffer): number {
    return this.callbackStampedFrames
      ? this.bufferedEndMs(buffer)
      : buffer.windowStartMs + (buffer.totalSamples / this.sampleRate) * 1000;
  }

  /** Capture time (ms) just past the last buffered chunk; the window start when nothing is buffered. */
  private bufferedEndMs(buffer: SpeakerBuffer): number {
    const n = buffer.chunks.length;
    if (n === 0) return buffer.windowStartMs;
    return buffer.chunkStartMs[n - 1] + (buffer.chunks[n - 1].length / this.sampleRate) * 1000;
  }

  /** Capture time (ms) of buffered sample `sample`, counted from the first buffered sample, read
   *  through the stamp of the chunk that holds it. Past the end, it continues from the last chunk. */
  private captureTimeAt(buffer: SpeakerBuffer, sample: number): number {
    let rest = sample;
    for (let i = 0; i < buffer.chunks.length; i++) {
      const n = buffer.chunks[i].length;
      if (rest < n) return buffer.chunkStartMs[i] + (rest / this.sampleRate) * 1000;
      rest -= n;
    }
    return this.bufferedEndMs(buffer) + (rest / this.sampleRate) * 1000;
  }

  /** Index of the first buffered sample captured at or after `tMs`. */
  private sampleCapturedAt(buffer: SpeakerBuffer, tMs: number): number {
    let base = 0;
    for (let i = 0; i < buffer.chunks.length; i++) {
      const n = buffer.chunks[i].length;
      const startMs = buffer.chunkStartMs[i];
      if (tMs <= startMs) return base;
      const endMs = startMs + (n / this.sampleRate) * 1000;
      if (tMs < endMs) return base + Math.floor(((tMs - startMs) / 1000) * this.sampleRate);
      base += n;
    }
    return base;
  }

  /** Start index of the quietest chunk that begins within the last `sec` seconds of buffered audio
   *  (after the confirmed samples) — where a capped window is cut. The buffer end when none does. */
  private quietCutSample(buffer: SpeakerBuffer, sec: number): number {
    const from = buffer.totalSamples - sec * this.sampleRate;
    let pos = 0, cut = buffer.totalSamples, quietest = Infinity;
    for (const chunk of buffer.chunks) {
      if (pos >= from && pos > buffer.confirmedSamples) {
        const level = rms(chunk);
        if (level < quietest) { quietest = level; cut = pos; }
      }
      pos += chunk.length;
    }
    return cut;
  }

  /** Start index of the quietest chunk starting within [from, to] buffered samples (after the
   *  confirmed ones) — where a backlog window is cut. `to` when none does. */
  private quietCutBetween(buffer: SpeakerBuffer, from: number, to: number): number {
    let pos = 0, cut = to, quietest = Infinity;
    for (const chunk of buffer.chunks) {
      if (pos > to) break;
      if (pos >= from && pos > buffer.confirmedSamples) {
        const level = rms(chunk);
        if (level < quietest) { quietest = level; cut = pos; }
      }
      pos += chunk.length;
    }
    return Math.max(1, Math.min(cut, to));
  }

  /** A quiet voice's final answered (see `quietVoice`): publish each of its own segments, timed within
   *  the audio its request carried, and confirm exactly that audio. Audio fed after it was sent (or
   *  past a hard cap's cut) stays for the next window; with none, the buffer is reset as after a final. */
  private finishQuietWindow(buffer: SpeakerBuffer, segments: WhisperSegment[] | undefined): void {
    const end = Math.min(buffer.confirmedSamples + buffer.answerSamples, buffer.capCutSample ?? Infinity, buffer.totalSamples);
    const at = (sample: number) => this.callbackStampedFrames ? this.captureTimeAt(buffer, sample)
      : buffer.windowStartMs + ((sample - buffer.confirmedSamples) / this.sampleRate) * 1000;
    // The whole answer is judged as a final's text is; each segment then only by the rules that do not
    // depend on its length (known phrases, credits, repetition).
    const own = (segments ?? []).filter((seg) => (seg.text || '').trim());
    const whole = own.map((seg) => seg.text.trim()).join(' ');
    let published = 0;
    for (const seg of whole && !this.junk(buffer, whole) ? own : []) {
      const text = seg.text.trim();
      const from = Math.max(buffer.confirmedSamples, buffer.confirmedSamples + Math.floor(seg.start * this.sampleRate));
      const to = Math.min(end, buffer.confirmedSamples + Math.floor(seg.end * this.sampleRate));
      if (!(to > from) || isHallucination(text, { voiced: true }) || text === buffer.lastConfirmedText || !this.onSegmentConfirmed) continue;
      this.publishConfirmed(buffer, text, at(from), at(to), `${buffer.speakerId}:${buffer.sequenceNumber}`, true);
      buffer.sequenceNumber++;
      buffer.lastConfirmedText = text;
      published++;
    }
    log(`[SpeakerStreams] Quiet voice final for ${speakerInLog(buffer.speakerName)}: ${published} segment(s) published ` +
        `over ${((end - buffer.confirmedSamples) / this.sampleRate).toFixed(1)}s`);
    buffer.capCutSample = undefined;
    if (!published) this.markVoiceWithoutText(buffer, end, whole);
    const outcome: Outcome = published ? 'transcribed' : 'no-speech';
    if (end >= buffer.totalSamples) { this.fullReset(buffer, outcome); return; }
    this.account(buffer, outcome, end - buffer.confirmedSamples);
    const retainedStartMs = at(end);
    buffer.confirmedSamples = end;
    this.trimBuffer(buffer);
    // Anything still in flight was cut from the old window start; the rest is a fresh window.
    this.supersedeAll(buffer);
    buffer.idleSubmitted = false;
    buffer.lastTranscript = '';
    buffer.lastTranscriptEndSample = undefined;
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.windowStartMs = retainedStartMs;
    buffer.pendingDraftText = '';
  }

  /** The hard-cap request answered: publish its text as the confirmed segment for the capped window,
   *  then continue the turn from the cut with the audio fed since. An empty or junk answer falls back
   *  to the last transcript only when that transcript lies within the cut. */
  private finishCappedWindow(buffer: SpeakerBuffer, transcript: string): void {
    const cut = Math.min(buffer.capCutSample ?? buffer.totalSamples, buffer.totalSamples);
    buffer.capCutSample = undefined;
    let text = (transcript || '').trim();
    let heardTo = cut;
    if (!text || this.junk(buffer, text)) {
      const withinCut = buffer.lastTranscriptEndSample !== undefined && buffer.lastTranscriptEndSample <= cut;
      text = withinCut ? buffer.lastTranscript : '';
      if (text) heardTo = Math.max(buffer.confirmedSamples, buffer.lastTranscriptEndSample!);
    }
    const startMs = buffer.windowStartMs;
    if (text && !this.junk(buffer, text) && text !== buffer.lastConfirmedText && this.onSegmentConfirmed) {
      this.publishConfirmed(buffer, text, startMs, this.captureTimeAt(buffer, heardTo), `${buffer.speakerId}:${buffer.sequenceNumber}`);
      buffer.sequenceNumber++;
      buffer.lastConfirmedText = text;
      this.clearStaleDraft(buffer, startMs);
    } else if (buffer.pendingDraftText && this.onSegmentPending) {
      // Nothing usable for the capped window: withdraw its draft rather than confirm stale text.
      this.onSegmentPending(buffer.speakerId, buffer.speakerName, '', buffer.pendingDraftStartMs);
    }
    log(`[SpeakerStreams] Hard cap finalized for ${speakerInLog(buffer.speakerName)} (${(cut / this.sampleRate).toFixed(1)}s)`);
    if (!text) this.markVoiceWithoutText(buffer, cut, transcript);
    else this.markVoiceInRange(buffer, heardTo, cut, VOICE_WITHOUT_TEXT);
    this.account(buffer, text ? 'transcribed' : 'no-speech', Math.max(0, cut - buffer.confirmedSamples));
    buffer.confirmedSamples = cut;
    const retainedStartMs = this.captureTimeAt(buffer, cut);
    this.trimBuffer(buffer);
    buffer.lastTranscript = '';
    buffer.lastTranscriptEndSample = undefined;
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.windowStartMs = retainedStartMs;
    buffer.pendingDraftText = '';
  }

  /**
   * Full reset — discard everything. Used on speaker change and idle cleanup.
   */
  private fullReset(buffer: SpeakerBuffer, outcome: Outcome, reason?: string): void {
    this.account(buffer, outcome, this.unconfirmedSamples(buffer), reason);
    if (buffer.retired && this.routes.get(buffer.routeKey) === buffer) {
      this.routes.delete(buffer.routeKey);
      buffer.retryAtMs = undefined;
    }
    // Whatever this buffer held up may publish now (flushHeld re-checks every hold).
    queueMicrotask(() => this.flushHeld());
    buffer.absBase = 0;
    buffer.submittedAbsEnd = 0;
    buffer.chunks = [];
    buffer.chunkStartMs = [];
    buffer.totalSamples = 0;
    buffer.confirmedSamples = 0;
    buffer.lastTranscript = '';
    buffer.confirmCount = 0;
    buffer.lastWords = [];
    buffer.inFlight = false;
    // A fresh map, never a clear(): a detached stretch shares the old one and still owes its answers.
    buffer.outstanding = new Map();
    buffer.lastAcceptedSeq = 0;
    buffer.windowStartMs = Date.now();
    buffer.bufferStartMs = Date.now();
    buffer.lastAudioTimestamp = Date.now();
    buffer.idleSubmitted = false;
    buffer.pendingFinal = false;
    buffer.carryForwardSamples = 0;
    buffer.lastFedEndMs = undefined;
    buffer.submittedEndSample = undefined;
    buffer.lastTranscriptEndSample = undefined;
    buffer.capCutSample = undefined;
    buffer.overSilenceCounted = [];
    buffer.generation++;
  }
}
