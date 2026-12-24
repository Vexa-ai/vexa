/**
 * Which words of a row are another lane's words, heard a second time, or no words at all.
 *
 * Every audible lane gets the same mixed sound, and a lane also gets some of the sound before its
 * source began and after it stopped. So a phrase of one person can be transcribed on two lanes.
 * Loudness cannot settle whose it was: it is the same sound on both. What can is when each source
 * sounded and when each word was heard. A word is left out of a row only when
 *   1. its own source was not sounding then, another source was, and that source's lane has words
 *      there; or
 *   2. both sources were sounding, both lanes have the same phrase at the same time, and the
 *      sentence it belongs to began with the other source; or
 *   3. the mix was near-silent under it, or the row holds far more than the sound under it had time for.
 * In 1 and 2 the other lane's copy stays, so a phrase is never lost this way. A word with no known
 * time is always kept.
 */
import type { TranscriptionSegment } from '@vexa/transcribe-whisper';
import { longestCommonContiguous, type TeamsContestRow } from './contested-words.js';

export interface TimedWord { normalized: string; startMs: number; endMs: number }
export interface Stretch { startMs: number; endMs: number }

/** When a source really sounded, oldest first; the last stretch may be open (Infinity). */
export type Sounding = (csrc: number) => Stretch[];

/** How loud the mix was. Both answer undefined for a stretch that is no longer kept. */
export interface MixLoudness {
  loudest(startMs: number, endMs: number): number | undefined;
  /** For how long it was louder than `rms`. */
  audibleMs(startMs: number, endMs: number, rms: number): number | undefined;
}

/** A word's time may be off by this much against a source's marks. */
const MARK_SLACK_MS = 250;
/** The least a source must have sounded during a row for the row to be its speech. */
const MIN_OWN_MS = 150;
/** Two lanes' words this close are over the same sound. */
const SAME_SOUND_MS = 500;
/** The same word on two lanes, at most this far apart, is the same utterance of it. */
const SAME_WORD_MS = 700;
/** Words of one sentence on two lanes are at most this far apart, badly placed ones included. */
const SAME_SENTENCE_MS = 1500;
/** Fewer words, heard differently on two lanes, may share no word at all. */
const LONG_ENOUGH_TO_COMPARE = 4;
/** Between two shared words, at most this many may have been heard differently. */
const MISHEARD_BETWEEN = 2;
/** A lane with this many more words of the sentence before the phrase heard how the sentence began. */
const HEARD_THE_START = 2;
const MIN_PHRASE_WORDS = 2;
const MIN_PHRASE_CHARACTERS = 10;
/** Below this rms the mix is near silence: the level the transcription client uses for a whole segment. */
const NEAR_SILENCE_RMS = 0.004;
/** A row over less sound than `SCRAP_MS` with more letters than anyone says in that time was not heard:
 *  the service makes such sentences up over the end of a word. */
const SCRAP_MS = 1000;
const MOST_LETTERS_PER_SECOND = 25;

const middle = (word: Stretch): number => (word.startMs + word.endMs) / 2;
const soundingAt = (stretches: Stretch[], tMs: number, slackMs = 0): boolean =>
  stretches.some((s) => s.startMs - slackMs <= tMs && tMs <= s.endMs + slackMs);

/** A word of a row's text and where it stands there. */
interface Token { normalized: string; start: number; end: number }

/** The letters and digits of a text, one by one: the service may split a word the text has whole. */
const lettersOf = (text: string): string[] => text.toLocaleLowerCase().match(/[\p{L}\p{N}]/gu) ?? [];

function tokenize(text: string): Token[] {
  return [...text.matchAll(/\p{N}+(?:[.,]\p{N}+)+|[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu)].map((match) =>
    ({ normalized: lettersOf(match[0]).join(''), start: match.index, end: match.index + match[0].length }));
}

/** The words of an answer on the meeting's clock. `clock` turns an offset in the audio into a time. */
export function timedWords(segments: TranscriptionSegment[], clock: (offsetMs: number) => number): TimedWord[] {
  return segments.flatMap((segment) => segment.words ?? [])
    .map((word) => ({ normalized: lettersOf(String(word.word ?? '')).join(''), start: Number(word.start), end: Number(word.end) }))
    .filter((word) => word.normalized && Number.isFinite(word.start) && Number.isFinite(word.end))
    .map((word) => ({ normalized: word.normalized, startMs: clock(word.start * 1000), endMs: clock(word.end * 1000) }));
}

/** A row and the time of each of its words, by position; undefined where no answer placed it. */
export interface HeardRow {
  row: TeamsContestRow;
  words: Array<TimedWord | undefined>;
  /** For each word, the position of the first and the last word of its sentence. */
  sentences: Array<{ first: number; last: number }>;
  /** Positions of the words with near-silence under them. */
  unheard: Set<number>;
}

/** Place a row's words in time, and find those with nothing to hear under them. Asked while the mix
 *  under the row is still remembered; the result is kept with the row. */
export function heardRow(row: TeamsContestRow, answers: TimedWord[][], mix: MixLoudness): HeardRow {
  const tokens = tokenize(row.text);
  const words = placedWords(tokens, answers);
  const isSilent = (word: TimedWord): boolean =>
    (mix.loudest(word.startMs - MARK_SLACK_MS, word.endMs + MARK_SLACK_MS) ?? Infinity) < NEAR_SILENCE_RMS;
  const audibleMs = (row.endMs > row.startMs ? mix.audibleMs(row.startMs, row.endMs, NEAR_SILENCE_RMS) : undefined) ?? Infinity;
  const isMadeUp = audibleMs < SCRAP_MS && lettersOf(row.text).length > audibleMs / 1000 * MOST_LETTERS_PER_SECOND + 1;
  const unheard = new Set(words.flatMap((word, i) => isMadeUp || (word && isSilent(word)) ? [i] : []));
  return { row, words, sentences: sentencesOf(row.text, tokens), unheard };
}

/** The time of each word, by the newest answer that holds most of the row from its first letter. */
function placedWords(tokens: Token[], answers: TimedWord[][]): HeardRow['words'] {
  const letters = tokens.flatMap(({ normalized }) => [...normalized].map((letter) => ({ normalized: letter })));
  for (const answer of [...answers].reverse()) {
    const heard = answer.flatMap((word) => [...word.normalized].map((letter) => ({ normalized: letter, word })));
    const match = longestCommonContiguous(letters, heard);
    if (match.leftStart !== 0 || match.length < Math.max(1, letters.length * 0.6)) continue;
    let at = 0;
    return tokens.map(({ normalized }) => {
      const first = at;
      at += [...normalized].length;
      if (at > match.length) return undefined;
      return { normalized, startMs: heard[match.rightStart + first].word.startMs, endMs: heard[match.rightStart + at - 1].word.endMs };
    });
  }
  return tokens.map(() => undefined);
}

function sentencesOf(text: string, tokens: Token[]): HeardRow['sentences'] {
  const sentences: HeardRow['sentences'] = [];
  let first = 0;
  tokens.forEach((token, i) => {
    if (i < tokens.length - 1 && !/[.!?…。！？]\s/u.test(text.slice(token.end, tokens[i + 1].start))) return;
    const sentence = { first, last: i };
    for (let at = first; at <= i; at++) sentences.push(sentence);
    first = i + 1;
  });
  return sentences;
}

/** The row's text without the words that are not its own. Unchanged when all of them are. */
export function ownText(heard: HeardRow, others: HeardRow[], sounding: Sounding): string {
  const leftOut = wordsLeftOut(heard, others, sounding);
  if (leftOut.size === 0) return heard.row.text;
  const { text } = heard.row;
  const tokens = tokenize(text);
  return tokens.map((token, i) => leftOut.has(i) ? '' : text.slice(token.start, tokens[i + 1]?.start ?? text.length)).join('').trim();
}

function wordsLeftOut(heard: HeardRow, others: HeardRow[], sounding: Sounding): Set<number> {
  const { row, words } = heard;
  const own = sounding(row.csrc);
  const leftOut = new Set(heard.unheard);
  const ownMs = own.reduce((ms, s) => ms + Math.max(0, Math.min(s.endMs, row.endMs) - Math.max(s.startMs, row.startMs)), 0);
  const isOwn = (word: TimedWord | undefined): boolean => !!word && soundingAt(own, middle(word), MARK_SLACK_MS);

  /** Words that by the marks are another source's. */
  const foreign = new Set<number>();
  for (const other of others) {
    const theirs = sounding(other.row.csrc);
    const isTheirs = (word: TimedWord | undefined, i: number): word is TimedWord =>
      !!word && !other.unheard.has(i) && soundingAt(theirs, middle(word), MARK_SLACK_MS);
    const kept = other.words.filter(isTheirs);
    if (kept.length === 0) continue;
    words.forEach((word, i) => {
      if (!word) return;
      // The end of a turn, after its source stopped: whatever is there is the next source beginning.
      const isAfterwards = ownMs < MIN_OWN_MS && kept.some((copy) => copy.startMs < row.endMs && copy.endMs > row.startMs);
      const isElsewhere = !isOwn(word) && soundingAt(theirs, middle(word))
        && kept.some((copy) => Math.abs(middle(copy) - middle(word)) <= SAME_SOUND_MS);
      if (isAfterwards || isElsewhere) foreign.add(i);
    });
    const shared = phrasesShared(heard, other, (i, j) => isOwn(words[i]) && isTheirs(other.words[j], j));
    for (const phrase of shared.flatMap((whole) => bySentence(whole, heard, other))) {
      const [here, there] = [sentenceOf(heard, phrase.first, phrase.last), sentenceOf(other, phrase.otherFirst, phrase.otherLast)];
      const sentence = { startMs: Math.min(here.startMs, there.startMs), endMs: Math.max(here.endMs, there.endMs) };
      const headStart = (phrase.first - heard.sentences[phrase.first].first) - (phrase.otherFirst - other.sentences[phrase.otherFirst].first);
      const isMine = Math.abs(headStart) >= HEARD_THE_START ? headStart > 0 : isWhose(sentence, own, theirs) ?? row.csrc < other.row.csrc;
      if (isMine) continue;
      // A lane that came in on the middle of the sentence has its beginning misheard. One whose source began
      // with this sentence said that beginning itself.
      const cameInLate = headStart <= -HEARD_THE_START && !own.some((s) => Math.abs(s.startMs - here.startMs) <= SAME_WORD_MS);
      const from = cameInLate ? heard.sentences[phrase.first].first : phrase.first;
      for (let at = from; at <= phrase.last; at++) leftOut.add(at);
    }
  }
  for (const i of withoutSoleCopies(foreign, heard, others)) leftOut.add(i);
  return leftOut;
}

/** `foreign` without the runs of words, long enough to compare, of which other lanes have almost
 *  nothing around that time: those are not a second hearing, whatever the marks say. */
function withoutSoleCopies(foreign: Set<number>, { words }: HeardRow, others: HeardRow[]): number[] {
  const elsewhere = others.flatMap((other) => other.words.filter((word, i) => word && !other.unheard.has(i)) as TimedWord[]);
  const runs: number[][] = [];
  for (const i of [...foreign].sort((a, b) => a - b)) {
    if (runs.at(-1)?.at(-1) === i - 1) runs.at(-1)!.push(i);
    else runs.push([i]);
  }
  return runs.filter((run) => {
    const shared = run.filter((i) => elsewhere.some((other) =>
      isSameWord(other.normalized, words[i]!.normalized) && Math.abs(middle(other) - middle(words[i]!)) <= SAME_SENTENCE_MS));
    return run.length < LONG_ENOUGH_TO_COMPARE || shared.length / run.length > 0.25;
  }).flat();
}

/** The same word, or one cut short: "train" for "training". */
const isSameWord = (a: string, b: string): boolean =>
  a === b || (Math.min(a.length, b.length) >= 4 && (a.startsWith(b) || b.startsWith(a)));

interface SharedPhrase { first: number; last: number; otherFirst: number; otherLast: number }

/** `sharedPhrases`, looked for from the same side whichever row asks, so that both rows see the same ones. */
function phrasesShared(heard: HeardRow, other: HeardRow, comparable: (i: number, j: number) => boolean): SharedPhrase[] {
  if (heard.row.csrc < other.row.csrc) return sharedPhrases(heard.words, other.words, comparable);
  return sharedPhrases(other.words, heard.words, (j, i) => comparable(i, j))
    .map(({ first, last, otherFirst, otherLast }) => ({ first: otherFirst, last: otherLast, otherFirst: first, otherLast: last }));
}

/** Phrases both rows hold at the same time, in order, allowing a word or two heard differently inside. */
function sharedPhrases(
  words: HeardRow['words'], others: HeardRow['words'], comparable: (i: number, j: number) => boolean,
): SharedPhrase[] {
  const phrases: Array<SharedPhrase & { count: number; characters: number }> = [];
  let next = 0;
  words.forEach((word, i) => {
    if (!word) return;
    const j = others.findIndex((other, at) => at >= next && !!other && isSameWord(other.normalized, word.normalized)
      && Math.abs(middle(other) - middle(word)) <= SAME_WORD_MS && comparable(i, at));
    if (j < 0) return;
    next = j + 1;
    const open = phrases.at(-1);
    if (open && i - open.last - 1 <= MISHEARD_BETWEEN && j - open.otherLast - 1 <= MISHEARD_BETWEEN) {
      Object.assign(open, { last: i, otherLast: j, count: open.count + 1, characters: open.characters + word.normalized.length });
    } else {
      phrases.push({ first: i, last: i, otherFirst: j, otherLast: j, count: 1, characters: word.normalized.length });
    }
  });
  return phrases.filter((phrase) => phrase.count >= MIN_PHRASE_WORDS && phrase.characters >= MIN_PHRASE_CHARACTERS);
}

/** One part per sentence: the next sentence of a shared phrase may be another person's. */
function bySentence(phrase: SharedPhrase, heard: HeardRow, other: HeardRow): SharedPhrase[] {
  for (let i = phrase.first; i < phrase.last; i++) {
    if (heard.sentences[i].last !== i) continue;
    for (let j = phrase.otherFirst; j < phrase.otherLast; j++) {
      const [mine, copy] = [heard.words[i], other.words[j]];
      if (other.sentences[j].last !== j || !mine || !copy || Math.abs(middle(mine) - middle(copy)) > SAME_WORD_MS) continue;
      return [
        { ...phrase, last: i, otherLast: j },
        ...bySentence({ ...phrase, first: i + 1, otherFirst: j + 1 }, heard, other),
      ];
    }
  }
  return [phrase];
}

/** From the first to the last word of the sentence around words [first, last] of a row. By the middle of
 *  a word: the service often begins a word early, in the pause before it. */
function sentenceOf({ words, sentences }: HeardRow, first: number, last: number): Stretch {
  const placed = words.slice(sentences[first].first, sentences[last].last + 1).filter((word) => word !== undefined);
  return { startMs: Math.min(...placed.map(middle)), endMs: Math.max(...placed.map(middle)) };
}

/** True when a sentence is `own`, false when it is `theirs`; undefined when the marks do not say. It
 *  is whoever alone was sounding when it began, else whoever began nearer to it, else the same by its end. */
function isWhose(sentence: Stretch, own: Stretch[], theirs: Stretch[]): boolean | undefined {
  for (const edge of ['startMs', 'endMs'] as const) {
    const [mine, rival] = [own, theirs].map((stretches) => soundingAt(stretches, sentence[edge], MARK_SLACK_MS));
    if (mine !== rival) return mine;
    const [myGap, rivalGap] = [own, theirs].map((stretches) => Math.min(...stretches.map((s) => Math.abs(s[edge] - sentence[edge]))));
    if (Math.min(myGap, rivalGap) <= SAME_WORD_MS && myGap !== rivalGap) return myGap < rivalGap;
  }
  return undefined;
}
