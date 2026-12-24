/**
 * Detect a phrase that two lanes both transcribed from the same mixed audio.
 *
 * A phrase is contested only when rows from different sources meet all three conditions:
 *   1. their routed audio overlaps in time;
 *   2. their text holds the same contiguous phrase, long enough;
 *   3. the word times of that phrase are close across the two lanes.
 *
 * This finds a duplicate; it does not say whose words they were. Missing or distant word times
 * mean no contest, never a wider guess.
 */
import type { TranscriptionSegment } from '@vexa/transcribe-whisper';

export interface TeamsContestRow {
  csrc: number;
  sourceKey: string;
  segmentId: string;
  text: string;
  startMs: number;
  endMs: number;
  completed: boolean;
}

/** One transcription result for a turn, kept for its word times. */
export interface TeamsContestSubmission {
  sourceKey: string;
  segments: TranscriptionSegment[];
  /** When it was observed; used only to bound retention. The detector ignores it. */
  observedAtMs?: number;
}

/** A stretch of mixed audio that was routed to one source's lane. */
export interface TeamsRoutedSpan {
  csrc: number;
  startMs: number;
  endMs: number;
}

export interface TeamsWordContest {
  leftSegmentId: string;
  rightSegmentId: string;
  leftCsrc: number;
  rightCsrc: number;
  leftTokenStart: number;
  rightTokenStart: number;
  tokenLength: number;
  contestedText: string;
  sharedRoutedMs: number;
  medianWordDeltaMs: number;
}

export interface TeamsContestConfig {
  minSharedRoutedMs?: number;
  minMatchedTokens?: number;
  minMatchedCharacters?: number;
  minSingleMatchedCharacters?: number;
  maxMedianWordDeltaMs?: number;
}

/** A word of a row, with its character positions. */
interface Token { normalized: string; start: number; end: number }
interface WordInterval { startMs: number; endMs: number }

const DEFAULT_CONTEST_CONFIG: Required<TeamsContestConfig> = {
  minSharedRoutedMs: 250,
  minMatchedTokens: 2,
  minMatchedCharacters: 10,
  /** Two rows that are each one identical word of at least this length also count. */
  minSingleMatchedCharacters: 6,
  maxMedianWordDeltaMs: 1500,
};

/** The contested phrase between two completed rows of different sources, or null. */
export function detectTeamsWordContest(
  left: TeamsContestRow,
  right: TeamsContestRow,
  submissions: TeamsContestSubmission[],
  spans: TeamsRoutedSpan[],
  options: TeamsContestConfig = {},
): TeamsWordContest | null {
  if (!left.completed || !right.completed || left.csrc === right.csrc) return null;
  const floorMs = Math.max(left.startMs, right.startMs);
  const ceilingMs = Math.min(left.endMs, right.endMs);
  if (!(ceilingMs > floorMs)) return null;
  const config = { ...DEFAULT_CONTEST_CONFIG, ...options };
  const routedMs = sharedRoutedMs(spans, left.csrc, right.csrc, floorMs, ceilingMs);
  if (routedMs < config.minSharedRoutedMs) return null;

  const leftTokens = tokenize(left.text);
  const rightTokens = tokenize(right.text);
  const match = longestCommonContiguous(leftTokens, rightTokens);
  if (!match.length) return null;
  const contestedText = left.text.slice(leftTokens[match.leftStart].start, leftTokens[match.leftStart + match.length - 1].end);
  const characters = contestedText.replace(/\s+/g, '').length;
  const isPhrase = match.length >= config.minMatchedTokens && characters >= config.minMatchedCharacters;
  const isOneSameWord = leftTokens.length === 1 && rightTokens.length === 1 && characters >= config.minSingleMatchedCharacters;
  if (!isPhrase && !isOneSameWord) return null;

  const leftTimes = wordTimes(left, submissions);
  const rightTimes = wordTimes(right, submissions);
  const deltas: number[] = [];
  for (let i = 0; i < match.length; i++) {
    const a = leftTimes.get(match.leftStart + i);
    const b = rightTimes.get(match.rightStart + i);
    if (!a || !b) return null;
    deltas.push(Math.abs((a.startMs + a.endMs - b.startMs - b.endMs) / 2));
  }
  const medianWordDeltaMs = median(deltas);
  if (medianWordDeltaMs > config.maxMedianWordDeltaMs) return null;

  return {
    leftSegmentId: left.segmentId,
    rightSegmentId: right.segmentId,
    leftCsrc: left.csrc,
    rightCsrc: right.csrc,
    leftTokenStart: match.leftStart,
    rightTokenStart: match.rightStart,
    tokenLength: match.length,
    contestedText,
    sharedRoutedMs: Math.round(routedMs),
    medianWordDeltaMs: Math.round(medianWordDeltaMs),
  };
}

/** The row's text with each contested phrase wrapped as ⟦phrase⟧{CSRC a↔CSRC b}. Evaluation
 *  only: this notation never enters a published row. */
export function markTeamsWordContests(row: TeamsContestRow, contests: TeamsWordContest[]): string {
  const ranges = contests.flatMap((contest) => {
    if (contest.leftSegmentId === row.segmentId) return [{ start: contest.leftTokenStart, length: contest.tokenLength, rival: contest.rightCsrc }];
    if (contest.rightSegmentId === row.segmentId) return [{ start: contest.rightTokenStart, length: contest.tokenLength, rival: contest.leftCsrc }];
    return [];
  }).sort((a, b) => b.start - a.start || b.length - a.length);
  // From the last phrase to the first, so that the positions of the words before it still hold.
  const tokens = tokenize(row.text);
  let text = row.text;
  let marked = Infinity;
  for (const { start, length, rival } of ranges) {
    const first = tokens[start];
    const last = tokens[start + length - 1];
    if (start + length > marked) continue;
    marked = start;
    if (first && last) text = `${text.slice(0, first.start)}⟦${text.slice(first.start, last.end)}⟧{CSRC ${row.csrc}↔CSRC ${rival}}${text.slice(last.end)}`;
  }
  return text;
}

/** A text's words, normalized for comparison. */
function tokenize(text: string): Token[] {
  return [...text.matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)].map((match) =>
    ({ normalized: normalize(match[0]), start: match.index, end: match.index + match[0].length }));
}

const normalize = (word: unknown): string => String(word ?? '')
  .toLocaleLowerCase()
  .replace(/[’]/g, "'")
  .replace(/[^\p{L}\p{N}']/gu, '');

// ── the three conditions, in the order they are tested ──────────────────────────────────────────

/** 1. Time inside [floorMs, ceilingMs] during which audio was routed to both sources. */
function sharedRoutedMs(spans: TeamsRoutedSpan[], leftCsrc: number, rightCsrc: number, floorMs: number, ceilingMs: number): number {
  const left = mergedIntervals(spans, leftCsrc);
  const right = mergedIntervals(spans, rightCsrc);
  let leftIndex = 0;
  let rightIndex = 0;
  let total = 0;
  while (leftIndex < left.length && rightIndex < right.length) {
    total += Math.max(0, Math.min(left[leftIndex].end, right[rightIndex].end, ceilingMs)
      - Math.max(left[leftIndex].start, right[rightIndex].start, floorMs));
    if (left[leftIndex].end < right[rightIndex].end) leftIndex++;
    else rightIndex++;
  }
  return total;
}

/** A source's routed audio as separate intervals, oldest first; frames 20 ms apart or less are joined. */
function mergedIntervals(spans: TeamsRoutedSpan[], csrc: number): Array<{ start: number; end: number }> {
  const rows = spans.filter((span) => span.csrc === csrc)
    .map((span) => ({ start: span.startMs, end: span.endMs }))
    .filter((span) => Number.isFinite(span.start) && Number.isFinite(span.end) && span.end >= span.start)
    .sort((left, right) => left.start - right.start);
  const merged: Array<{ start: number; end: number }> = [];
  for (const row of rows) {
    const last = merged[merged.length - 1];
    if (last && row.start <= last.end + 20) last.end = Math.max(last.end, row.end);
    else merged.push({ ...row });
  }
  return merged;
}

/** 2. The longest run of identical consecutive words in both rows. */
export function longestCommonContiguous(left: Array<{ normalized: string }>, right: Array<{ normalized: string }>): { leftStart: number; rightStart: number; length: number } {
  let best = { leftStart: 0, rightStart: 0, length: 0 };
  /** For each word of `right`, how long the run ending there was with the previous word of `left`. */
  let runs = new Uint16Array(right.length + 1);
  left.forEach((word, l) => {
    const next = new Uint16Array(right.length + 1);
    right.forEach((other, r) => {
      if (word.normalized !== other.normalized) return;
      const length = next[r + 1] = runs[r] + 1;
      if (length > best.length) best = { leftStart: l - length + 1, rightStart: r - length + 1, length };
    });
    runs = next;
  });
  return best;
}

/** 3. Where each word of a row sat in time: the median over that turn's transcription results. A result that
 *  does not hold most of the row from its first word says nothing; a word no result holds is absent. */
function wordTimes(row: TeamsContestRow, submissions: TeamsContestSubmission[]): Map<number, WordInterval> {
  const rowTokens = tokenize(row.text);
  const seen = rowTokens.map((): WordInterval[] => []);
  for (const { sourceKey, segments } of submissions) {
    if (sourceKey !== row.sourceKey) continue;
    const words = segments.flatMap((segment) => segment.words ?? [])
      .map((word) => ({ normalized: normalize(word.word), start: Number(word.start), end: Number(word.end) }))
      .filter((word) => word.normalized && Number.isFinite(word.start) && Number.isFinite(word.end));
    const match = longestCommonContiguous(rowTokens, words);
    const enough = Math.max(Math.min(3, rowTokens.length), Math.ceil(rowTokens.length * 0.6));
    if (!match.length || match.leftStart !== 0 || match.length < enough) continue;
    const heard = words.slice(match.rightStart, match.rightStart + match.length);
    const zeroMs = row.startMs - heard[0].start * 1000;
    heard.forEach((word, i) => seen[i].push({ startMs: zeroMs + word.start * 1000, endMs: zeroMs + word.end * 1000 }));
  }
  const times = new Map<number, WordInterval>();
  seen.forEach((at, i) => {
    if (at.length) times.set(i, { startMs: median(at.map((t) => t.startMs)), endMs: median(at.map((t) => t.endMs)) });
  });
  return times;
}

function median(values: number[]): number {
  const ordered = values.slice().sort((a, b) => a - b);
  const middle = Math.floor(ordered.length / 2);
  return ordered.length % 2 ? ordered[middle] : (ordered[middle - 1] + ordered[middle]) / 2;
}
