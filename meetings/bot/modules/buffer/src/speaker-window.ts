/**
 * One speaker's window: the audio whose text is not confirmed yet, and the cuts made to it.
 *
 * Audio is added at the end. Confirming text drops its audio from the front, so what is held is
 * always what the next submission sends. The window is emptied only when the turn ends.
 */

/** One segment of a Whisper answer; times are seconds from the start of the submitted audio. */
export interface WhisperSegment {
  text: string;
  start: number;
  end: number;
}

/** A piece of audio and when it was spoken. */
export interface AudioChunk {
  samples: Float32Array;
  startMs: number;
}

export interface SpeakerWindow {
  speakerId: string;
  speakerName: string;

  // Audio
  chunks: AudioChunk[];
  totalSamples: number;
  /** Counts every sample added, never reset: a position in the speaker's audio that dropping confirmed audio
   *  does not move. */
  fedSamples: number;

  // Time (ms)
  /** When the audio held now started. */
  windowStartMs: number;
  /** When audio was last fed. */
  lastAudioTimestamp: number;
  /** Earliest time a requestTranscription that is not forced may submit. */
  nextManualSubmitAtMs: number;

  // Agreement between answers
  lastTranscript: string;
  /** Position up to which lastTranscript heard the audio. */
  heardTo: number;
  lastWords: string[];
  /** Answers in a row equal to lastTranscript. */
  confirmCount: number;
  /** The last confirmed text: Whisper's prompt for the next call. */
  lastConfirmedText: string;
  /** Language of the last accepted answer; undefined until one arrives, never guessed. */
  lastLanguage?: string;

  // Requests
  inFlight: boolean;
  /** Position up to which the last request carries the audio held; 0 when it was not sent since the last cut. */
  sentTo: number;
  /** The last attempt of this turn has been sent; its answer is published as it is. */
  idleSubmitted: boolean;
  /** The turn was closed while a request was in flight: that answer covers audio cut off since, so it
   *  is discarded and the audio still held is submitted again. */
  pendingFinal: boolean;
  /** Raised on every reset; an answer to an older generation is stale. */
  generation: number;

  // The draft on screen
  /** Text of the draft now shown, or '' if none. */
  pendingDraftText: string;
  /** The window start the draft was published under. Readers replace a row by it. */
  pendingDraftStartMs: number;
  /** Counter behind segment ids. */
  sequenceNumber: number;
}

export function newSpeakerWindow(speakerId: string, speakerName: string, nowMs: number): SpeakerWindow {
  return {
    speakerId,
    speakerName,
    chunks: [],
    totalSamples: 0,
    fedSamples: 0,
    windowStartMs: nowMs,
    lastAudioTimestamp: nowMs,
    nextManualSubmitAtMs: nowMs,
    lastTranscript: '',
    heardTo: 0,
    lastWords: [],
    confirmCount: 0,
    lastConfirmedText: '',
    inFlight: false,
    sentTo: 0,
    idleSubmitted: false,
    pendingFinal: false,
    generation: 0,
    pendingDraftText: '',
    pendingDraftStartMs: nowMs,
    sequenceNumber: 0,
  };
}

/** Add audio at the end. Without `startMs` it follows the audio held, or starts now when none is. */
export function appendAudio(window: SpeakerWindow, samples: Float32Array, startMs: number | undefined, sampleRate: number, nowMs: number): void {
  const last = window.chunks.at(-1);
  const chunk = { samples, startMs: startMs ?? (last ? chunkEndMs(last, sampleRate) : nowMs) };
  if (!last) window.windowStartMs = chunk.startMs;
  window.chunks.push(chunk);
  window.totalSamples += samples.length;
  window.fedSamples += samples.length;
}

function chunkEndMs(chunk: AudioChunk, sampleRate: number): number {
  return chunk.startMs + (chunk.samples.length / sampleRate) * 1000;
}

/** The audio held, as one array. */
export function windowAudio(window: SpeakerWindow): Float32Array {
  const audio = new Float32Array(window.totalSamples);
  let offset = 0;
  for (const { samples } of window.chunks) {
    audio.set(samples, offset);
    offset += samples.length;
  }
  return audio;
}

/** The audio held that was added after `position`, as one array. */
export function audioAfter(window: SpeakerWindow, position: number): Float32Array {
  const audio = windowAudio(window);
  return audio.subarray(Math.max(0, audio.length - Math.max(0, window.fedSamples - position)));
}

/** When the audio held ends (ms), by its length: the arrival time of an answer would overstate it. */
export function windowEndMs(window: SpeakerWindow, sampleRate: number): number {
  return window.windowStartMs + (window.totalSamples / sampleRate) * 1000;
}

function forgetAnswers(window: SpeakerWindow): void {
  window.lastTranscript = '';
  window.confirmCount = 0;
  window.lastWords = [];
  window.sentTo = 0;
}

/**
 * Drop the audio of text just confirmed: up to Whisper's segment end when it is given (the audio
 * after it may hold speech not confirmed yet), else all of it. The window then starts when the audio
 * left over was spoken, however late the answer came. Answers must agree afresh.
 */
export function dropConfirmedAudio(window: SpeakerWindow, sampleRate: number, segmentEndSec?: number): void {
  let excess = segmentEndSec === undefined
    ? window.totalSamples
    // A count of samples turned into seconds comes back a hair under itself: it is not cut one sample short.
    : Math.min(Math.floor(segmentEndSec * sampleRate + 1e-6), window.totalSamples);
  const last = window.chunks.at(-1);
  if (last) {
    window.totalSamples -= excess;
    const kept: AudioChunk[] = [];
    for (const chunk of window.chunks) {
      if (excess >= chunk.samples.length) { excess -= chunk.samples.length; continue; }
      kept.push(excess > 0
        ? { samples: chunk.samples.subarray(excess), startMs: chunk.startMs + (excess / sampleRate) * 1000 }
        : chunk);
      excess = 0;
    }
    window.chunks = kept;
    window.windowStartMs = kept[0]?.startMs ?? chunkEndMs(last, sampleRate);
  }
  forgetAnswers(window);
  // A turn that closes now must not publish the draft of the window left behind. Its row stays on
  // screen until the next answer replaces it: clearing it here would make the live text flicker.
  window.pendingDraftText = '';
}

/**
 * Drop the audio after a turn boundary: it belongs to the next window. The answers so far described
 * the longer audio, so they are forgotten. Returns the seconds dropped.
 */
export function trimTailAfter(window: SpeakerWindow, tMs: number, sampleRate: number): number | 'boundary-before-window' {
  if (window.totalSamples === 0) return 0;
  const keep = Math.floor(((tMs - window.windowStartMs) / 1000) * sampleRate);
  if (keep >= window.totalSamples) return 0;
  // Cutting real speech is worse than one repeated segment.
  if (keep <= 0) return 'boundary-before-window';
  const dropped = window.totalSamples - keep;
  let excess = dropped;
  while (excess > 0 && window.chunks.length > 0) {
    const last = window.chunks.pop()!;
    const held = last.samples.length;
    if (held > excess) window.chunks.push({ ...last, samples: last.samples.subarray(0, held - excess) });
    excess -= Math.min(excess, held);
  }
  window.totalSamples = keep;
  forgetAnswers(window);
  return dropped / sampleRate;
}

/** Empty the window for the next turn and raise its generation, so answers in flight are ignored. */
export function fullReset(window: SpeakerWindow, nowMs: number): void {
  // Fresh arrays: a copy of the window taken before the reset keeps its audio.
  window.chunks = [];
  window.totalSamples = 0;
  forgetAnswers(window);
  window.inFlight = false;
  window.windowStartMs = nowMs;
  window.lastAudioTimestamp = nowMs;
  window.idleSubmitted = false;
  window.pendingFinal = false;
  window.generation++;
}
