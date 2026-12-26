/**
 * What speech-to-text returned that the lane does not publish: low-confidence output, text nobody said, and text
 * that repeats what was just confirmed. Pure functions.
 */

import type { TranscriptionResult, TranscriptionSegment, TranscriptionWord } from '@vexa/transcribe-whisper';

/** A transcribed segment in audio time. */
export interface TimedText {
  text: string;
  startMs: number;
  endMs: number;
  language: string;
  /** End, in seconds of audio time since the window's start. */
  relEnd: number;
  /** Word times, in seconds of audio time since the window's start. */
  words?: TranscriptionWord[];
}

/** Shortest repeat that counts. Two tokens is something a person really says twice. */
const TAIL_DEDUP_MIN_TOKENS = 3;

/** The result's segments, or none when it is empty or looks like noise. Phrases are not filtered here: people
 *  really say "Yes." and "Thank you.". A result without segments counts as one over the whole window. */
export function acceptedSegments(result: TranscriptionResult, languageIsSet: boolean, minLanguageProbability: number): TranscriptionSegment[] {
  if (!result.text?.trim()) return [];
  const probability = result.language_probability ?? 0;
  if (!languageIsSet && probability > 0 && probability < minLanguageProbability) return [];
  const first = result.segments?.[0];
  if (!first) return [{ text: result.text, start: 0, end: 0 }];
  const { no_speech_prob: noSpeech = 0, avg_logprob: logProb = 0, compression_ratio: compression = 1 } = withoutNulls(first);
  const seconds = (first.end || 0) - (first.start || 0);
  const noise = (noSpeech > 0.5 && logProb < -0.7) || (logProb < -0.8 && seconds < 2) || compression > 2.4;
  return noise ? [] : result.segments;
}

/** Some services send null for a score they do not have. */
function withoutNulls<T extends object>(scores: T): T {
  return Object.fromEntries(Object.entries(scores).filter(([, value]) => value !== null)) as T;
}

/** A segment in audio time, inside the window that starts at `windowStart` and is published up to `publishEnd`. Its
 *  own seconds and its words' count from the window's start.
 *  Times are optional in the answer: a segment without a length covers the window to its end. */
export function inAudioTime(segment: TranscriptionSegment, windowStart: number, publishEnd: number, language: string): TimedText {
  const start = segment.start || 0;
  const end = segment.end || 0;
  const endMs = end > start ? Math.min(publishEnd, windowStart + end * 1000) || publishEnd : publishEnd;
  return {
    text: segment.text.trim(), language, words: segment.words,
    startMs: windowStart + start * 1000, endMs,
    relEnd: Math.max(0, (endMs - windowStart) / 1000),
  };
}

/** How many tokens at the start of `text` only say the end of `confirmed` again. */
export function repeatedTokens(text: string, confirmed: string): number {
  const said = tokens(confirmed);
  const now = tokens(text);
  for (let n = Math.min(said.length, now.length); n >= TAIL_DEDUP_MIN_TOKENS; n--) {
    if (said.slice(-n).join(' ') === now.slice(0, n).join(' ')) return n;
  }
  return 0;
}

/** A token: a run of letters, digits and apostrophes. "e-mail" is two. */
const TOKEN = /[\p{L}\p{N}']+/gu;

/** Tokens for comparing: "Hello." matches "hello". */
const tokens = (text: string): string[] => text.toLowerCase().match(TOKEN) ?? [];

/** `text` without its first `count` tokens, counted as `repeatedTokens` counts them, and without the spaces,
 *  punctuation and dashes that followed them. A symbol that starts the next word ($, #, a quote) stays. */
export function withoutLeadingTokens(text: string, count: number): string {
  let end = 0;
  let n = 0;
  for (const m of text.matchAll(TOKEN)) {
    if (++n > count) break;
    end = m.index + m[0].length;
  }
  return text.slice(end).replace(/^[\s,.;:!?…–—，。、；：！？]+/u, '').trim();
}

/** How many letters, digits and apostrophes the first `count` tokens of `text` hold. */
export function leadingTokenChars(text: string, count: number): number {
  let chars = 0;
  let n = 0;
  for (const m of text.matchAll(TOKEN)) {
    if (++n > count) break;
    chars += m[0].length;
  }
  return chars;
}

/** How many words, from the first, lie wholly within the first `chars` letters, digits and apostrophes. Counted in
 *  characters, not tokens, so that text written without spaces, one token over many words, is cut where its text is. */
export function wordsWithinChars(words: TranscriptionWord[], chars: number): number {
  let n = 0;
  let taken = 0;
  for (const w of words) {
    n += (w.word.match(TOKEN) ?? []).reduce((sum, token) => sum + token.length, 0);
    if (n > chars) break;
    taken++;
  }
  return taken;
}
