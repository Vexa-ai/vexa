/**
 * What one Whisper answer means for a window: rejected, the final text, a stable prefix, or a draft.
 *
 * judgeAnswer only decides and changes nothing. The cases are checked in the order of AnswerVerdict,
 * and the first that fits wins.
 */
import { longestCommonWordPrefix, words } from './local-agreement.js';
import type { SpeakerWindow, WhisperSegment } from './speaker-window.js';

export type AnswerVerdict =
  /** Empty or invented text. */
  | { is: 'rejected'; invented: boolean }
  /** The answer to the last attempt of the turn. */
  | { is: 'final' }
  /** The leading segments are the same as in the answer before: they confirm, the rest is still forming. */
  | { is: 'prefix-confirmed'; confirmed: WhisperSegment[]; tail: string }
  /** The whole text came back the same as often as the settings ask. */
  | { is: 'whole-text-confirmed' }
  /** Still forming. */
  | { is: 'draft'; confirmCount: number };

/** @param text the answer's text, trimmed */
export function judgeAnswer(
  window: SpeakerWindow,
  text: string,
  segments: WhisperSegment[],
  confirmThreshold: number,
  isHallucination: (text: string) => boolean,
): AnswerVerdict {
  if (!text) return { is: 'rejected', invented: false };
  if (isHallucination(text)) return { is: 'rejected', invented: true };
  if (window.idleSubmitted) return { is: 'final' };

  const stable = stableSegments(segments, window.lastWords);
  if (stable > 0) {
    const tail = segments.slice(stable).map((s) => s.text.trim()).filter(Boolean).join(' ').trim();
    return { is: 'prefix-confirmed', confirmed: segments.slice(0, stable), tail };
  }
  const confirmCount = text === window.lastTranscript ? window.confirmCount + 1 : 1;
  return confirmCount >= confirmThreshold ? { is: 'whole-text-confirmed' } : { is: 'draft', confirmCount };
}

/**
 * How many leading segments lie wholly within the words this answer shares with the one before.
 * Words are compared, not segments, because Whisper cuts segments differently as audio grows. When
 * every word is shared nothing confirms here: the last words may still change.
 */
function stableSegments(segments: WhisperSegment[], previousWords: string[]): number {
  const current = wordsOf(segments);
  const shared = longestCommonWordPrefix(current, previousWords);
  if (shared === 0 || shared === current.length) return 0;
  let left = shared;
  let count = 0;
  for (const segment of segments) {
    left -= words(segment.text).length;
    if (left < 0) break;
    count++;
  }
  return count;
}

/** An answer's segments as one list of words. */
export function wordsOf(segments: WhisperSegment[]): string[] {
  return segments.flatMap((s) => words(s.text));
}
