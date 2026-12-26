/**
 * The rule: as a window is submitted to Whisper again and again, only the words that are the same across
 * N answers in a row may confirm; the text still forming stays pending.
 *
 * No audio, no I/O. N defaults to 3: on mixed meeting audio two matching answers still confirm text that
 * later changes. The caller also confirms what is pending when updates stop, so a strict N never leaves
 * words pending for ever.
 */

/** Split into non-empty whitespace-separated words. */
export function words(text: string): string[] {
  return text.trim().split(/\s+/).filter((w) => w.length > 0);
}

/** Length of the longest common leading run of two word arrays. */
export function longestCommonWordPrefix(a: string[], b: string[]): number {
  return commonWordPrefix([a, b]);
}

/** Length of the leading run identical across all of `arrays`. */
export function commonWordPrefix(arrays: string[][]): number {
  if (arrays.length === 0) return 0;
  const [first] = arrays;
  let n = 0;
  while (n < first.length && arrays.every((a) => a[n] === first[n])) n++;
  return n;
}

export interface AgreementSegment {
  text: string;
  /** End of the segment in audio time (ms). */
  endMs: number;
}

export interface AgreementResult {
  /** How many leading segments may confirm on this pass. */
  confirmCount: number;
  /** The recent answers' words to carry into the next pass, newest first, at most `agree - 1`.
   *  Empty after a confirmation: the rest agrees afresh. */
  history: string[][];
}

/**
 * How many leading segments of this answer may confirm: whole segments only, and none that ends more than a
 * second past the audio read.
 *
 * @param segments  this answer's segments
 * @param history   what the last call returned
 * @param spanEndMs end of the audio actually read
 * @param closing   the turn is ending: everything confirms
 * @param agree     answers in a row that must match
 */
export function localAgreement(
  segments: AgreementSegment[],
  history: string[][],
  spanEndMs: number,
  closing: boolean,
  agree = 3,
): AgreementResult {
  const currentWords = segments.flatMap((s) => words(s.text));
  if (closing) return { confirmCount: segments.length, history };

  const passes = [currentWords, ...history];
  const prefixLen = passes.length >= agree ? commonWordPrefix(passes.slice(0, agree)) : 0;

  let confirmCount = 0;
  if (prefixLen > 0 && prefixLen < currentWords.length) {
    let remaining = prefixLen;
    for (const s of segments) {
      const n = words(s.text).length;
      if (remaining < n) break;
      remaining -= n;
      confirmCount++;
    }
    while (confirmCount > 0 && segments[confirmCount - 1].endMs > spanEndMs + 1000) confirmCount--;
  }

  const next = confirmCount > 0 ? [] : [currentWords, ...history].slice(0, agree - 1);
  return { confirmCount, history: next };
}
