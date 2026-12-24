/**
 * The draft on screen and its final: every draft shown is later replaced by its final under the same
 * start time, or cleared. None is left on screen as unfinished.
 *
 * A reader's screen replaces a row by its start time. So a draft is finalized under the start it was
 * published with, and a text confirmed under another start clears the old draft first.
 */
import { windowEndMs, type SpeakerWindow } from './speaker-window.js';

/** How a log line names a speaker: by the length of the name, never the name itself. */
const speakerInLog = (name: string): string => `speaker (${name.length}-character name)`;

/** What the buffer publishes through, and the filter for text Whisper is known to invent. */
export interface Publisher {
  confirmed: ((speakerId: string, speakerName: string, transcript: string, bufferStartMs: number, bufferEndMs: number, segmentId: string, language?: string) => void) | null;
  pending: ((speakerId: string, speakerName: string, text: string, bufferStartMs: number, language?: string) => void) | null;
  isHallucination: (text: string) => boolean;
  sampleRate: number;
  now: () => number;
  log: (message: string) => void;
}

/** Publish `text` as confirmed for this span and count it. */
export function publishSpan(window: SpeakerWindow, text: string, startMs: number, endMs: number, out: Publisher): void {
  out.confirmed?.(window.speakerId, window.speakerName, text, startMs, endMs, `${window.speakerId}:${window.sequenceNumber}`, window.lastLanguage);
  window.sequenceNumber++;
  window.lastConfirmedText = text;
}

/**
 * Publish text as confirmed for all the audio held. The window stays as it is.
 * Invented text, and text equal to the last confirmed (an echo), are not published.
 */
export function publishConfirmed(window: SpeakerWindow, text: string, out: Publisher): void {
  if (!text || !out.confirmed) return;
  if (out.isHallucination(text)) {
    out.log(`[SpeakerStreams] [FILTERED] Hallucination in emit for ${speakerInLog(window.speakerName)}: ${text.length} characters`);
    return;
  }
  if (text === window.lastConfirmedText) {
    out.log(`[SpeakerStreams] Dedup skip for ${speakerInLog(window.speakerName)}: ${text.length} characters (same as last confirmed)`);
  } else {
    const endMs = window.totalSamples > 0 ? windowEndMs(window, out.sampleRate) : out.now();
    publishSpan(window, text, window.windowStartMs, endMs, out);
  }
  clearStaleDraft(window, out);
}

/** Show text as the window's draft and remember it with the start it went out under. */
export function publishDraft(window: SpeakerWindow, text: string, out: Publisher): void {
  if (!out.pending) return;
  window.pendingDraftText = text;
  window.pendingDraftStartMs = window.windowStartMs;
  out.pending(window.speakerId, window.speakerName, text, window.windowStartMs, window.lastLanguage);
}

/**
 * Turn the draft on screen into a final under its own start, or clear it when its text is already
 * confirmed or invented. Called when a turn closes, before the window is reset; does nothing the
 * second time.
 */
export function finalizeDraft(window: SpeakerWindow, out: Publisher): void {
  const text = window.pendingDraftText;
  if (!text) return;
  window.pendingDraftText = '';
  const startMs = window.pendingDraftStartMs;
  if (text !== window.lastConfirmedText && out.confirmed && !out.isHallucination(text)) {
    publishSpan(window, text, startMs, window.totalSamples > 0 ? windowEndMs(window, out.sampleRate) : startMs, out);
  } else {
    out.pending?.(window.speakerId, window.speakerName, '', startMs);
  }
}

/** The window's text is confirmed: clear the draft's row when it stands under another start. */
function clearStaleDraft(window: SpeakerWindow, out: Publisher): void {
  if (!window.pendingDraftText) return;
  window.pendingDraftText = '';
  if (Math.round(window.pendingDraftStartMs) !== Math.round(window.windowStartMs)) {
    out.pending?.(window.speakerId, window.speakerName, '', window.pendingDraftStartMs);
  }
}
