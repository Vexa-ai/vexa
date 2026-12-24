/**
 * Which words of a row are another lane's words, heard a second time, or no words at all.
 *
 * Every audible lane gets the same mixed sound, and a lane also gets some of the sound before its
 * source began and after it stopped. So a phrase of one person can be transcribed on two lanes.
 * Loudness cannot settle whose it was: it is the same sound on both. What can is when each source
 * sounded and when each word was heard.
 *
 * Two rows have the same phrase when a sentence of the one and a sentence of the other hold the same words
 * at the same times, for as long as both go on. One word heard differently there, and they are two
 * sentences: two people may have said them, and both stay. A shared phrase is left out of a row when
 *   1. the row's source was not sounding then and the other row's was; or
 *   2. both were sounding, and the sentence began with the other source.
 * And only when the other row itself keeps it. A lost word is worse than a doubled one, so whatever is
 * in doubt stays, and so does a word with no known time.
 *
 * Apart from that, a word is left out when the mix was near-silent under it, or when its row holds far
 * more than the sound under it had time for.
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
/** The same word on two lanes, at most this far apart, is the same utterance of it. */
const SAME_WORD_MS = 700;
/** A lane with this many more words of the sentence before the phrase heard how the sentence began. */
const HEARD_THE_START = 2;
/** Two people who both sound may well say the same short thing at once: "yes", "thank you". */
const MIN_PHRASE_WORDS = 2;
const MIN_PHRASE_CHARACTERS = 10;
/** Rows further apart than this share no sound. */
export const NEIGHBOUR_MS = 2000;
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

/** The positions of a sentence's first and last word. */
interface Sentence { first: number; last: number }

/** A row and the time of each of its words, by position; undefined where no answer placed it. */
export interface HeardRow {
  row: TeamsContestRow;
  words: Array<TimedWord | undefined>;
  sentences: Sentence[];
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

function sentencesOf(text: string, tokens: Token[]): Sentence[] {
  const sentences: Sentence[] = [];
  let first = 0;
  tokens.forEach((token, i) => {
    if (i < tokens.length - 1 && !/[.!?…。！？]\s/u.test(text.slice(token.end, tokens[i + 1].start))) return;
    sentences.push({ first, last: i });
    first = i + 1;
  });
  return sentences;
}

/** Whether what one row holds can depend on the other. */
export const areNeighbours = (a: Stretch, b: Stretch): boolean =>
  a.startMs <= b.endMs + NEIGHBOUR_MS && b.startMs <= a.endMs + NEIGHBOUR_MS;

/** The words one row holds too, and has the better claim to. See `copiesBy`. */
export type CopiesIn = (other: HeardRow, heard: HeardRow) => Copy[];

/** A row's text without the words that are not its own. Unchanged when all of them are. `rows` are the
 *  meeting's rows around it, their neighbours included. Rows decided together share one `copiesIn`. */
export function ownText(heard: HeardRow, rows: HeardRow[], sounding: Sounding, copiesIn: CopiesIn = copiesBy(sounding)): string {
  const leftOut = new Set([...heard.unheard, ...wordsKeptElsewhere(heard, rows, copiesIn)]);
  if (leftOut.size === 0) return heard.row.text;
  const { text } = heard.row;
  const tokens = tokenize(text);
  return tokens.map((token, i) => leftOut.has(i) ? '' : text.slice(token.start, tokens[i + 1]?.start ?? text.length)).join('').trim();
}

/**
 * The words that another row holds in this row's place and itself keeps. A row keeps every word it gives
 * up to nobody, so asking that of the other row is enough: no word can leave both. One word stands for
 * one word of a lane, the nearest: someone who says "yes" twice is not heard once.
 */
function wordsKeptElsewhere(heard: HeardRow, rows: HeardRow[], copiesIn: CopiesIn): number[] {
  const rivals = (of: HeardRow): HeardRow[] => rows.filter(({ row }) => row.csrc !== of.row.csrc && areNeighbours(row, of.row));
  return rivals(heard).flatMap((other) => {
    const copies = copiesIn(other, heard);
    if (copies.length === 0) return [];
    const givenUp = new Set(rivals(other).flatMap((third) => copiesIn(third, other).map(({ mine }) => mine)));
    const claims = rivals(other).filter(({ row }) => row.csrc === heard.row.csrc && row.segmentId !== heard.row.segmentId)
      .flatMap((sibling) => copiesIn(other, sibling));
    const isNearest = (copy: Copy): boolean =>
      ![...copies, ...claims].some((claim) => claim !== copy && claim.theirs === copy.theirs && claim.apartMs <= copy.apartMs);
    return copies.filter((copy) => !givenUp.has(copy.theirs) && isNearest(copy)).map(({ mine }) => mine);
  });
}

/** A word of a row, by position, that another row holds too and has the better claim to. */
export interface Copy { mine: number; theirs: number; apartMs: number }

/** Finds the words of `heard` that `other` holds too, and that the marks give to `other`'s source. While
 *  the marks stay as they are, one pair of rows is asked about many times and compared once. */
export function copiesBy(sounding: Sounding): CopiesIn {
  const known = new Map<HeardRow, Map<HeardRow, Copy[]>>();
  return (other, heard) => remembered(remembered(known, heard, () => new Map()), other, () => findCopies(other, heard, sounding));
}

function findCopies(other: HeardRow, heard: HeardRow, sounding: Sounding): Copy[] {
  const shared = sharedPhrases(heard, other);
  if (shared.length === 0) return [];
  const { row, words } = heard;
  const [own, theirs] = [sounding(row.csrc), sounding(other.row.csrc)];
  const ownMs = own.reduce((ms, s) => ms + Math.max(0, Math.min(s.endMs, row.endMs) - Math.max(s.startMs, row.startMs)), 0);
  const isOwn = (word: TimedWord): boolean => ownMs >= MIN_OWN_MS && soundingAt(own, middle(word), MARK_SLACK_MS);
  return shared.flatMap(({ mine, copy, words: phrase }) => {
    const pairs = phrase
      .filter(({ theirs: at }) => !other.unheard.has(at) && soundingAt(theirs, middle(other.words[at]!), MARK_SLACK_MS));
    const contested = pairs.filter((pair) => isOwn(words[pair.mine]!));
    const isPhrase = contested.length >= MIN_PHRASE_WORDS
      && contested.reduce((letters, pair) => letters + words[pair.mine]!.normalized.length, 0) >= MIN_PHRASE_CHARACTERS;
    if (isPhrase && !isMine()) return pairs;
    return pairs.filter((pair) => !contested.includes(pair));

    function isMine(): boolean {
      const headStart = (pairs[0].mine - mine.first) - (pairs[0].theirs - copy.first);
      if (Math.abs(headStart) >= HEARD_THE_START) return headStart > 0;
      const [here, there] = [spanOf(heard, mine), spanOf(other, copy)];
      const sentence = { startMs: Math.min(here.startMs, there.startMs), endMs: Math.max(here.endMs, there.endMs) };
      return isWhose(sentence, own, theirs) ?? row.csrc < other.row.csrc;
    }
  });
}

/** Two sentences of two rows and the phrase they share. */
interface SharedPhrase { mine: Sentence; copy: Sentence; words: Copy[] }

/** Kept as long as both rows are: it depends on nothing but their words, which never change. */
const phrases = new WeakMap<HeardRow, WeakMap<HeardRow, SharedPhrase[]>>();

function sharedPhrases(heard: HeardRow, other: HeardRow): SharedPhrase[] {
  return remembered(remembered(phrases, heard, () => new WeakMap()), other, () =>
    heard.sentences.flatMap((mine) => other.sentences.map((copy) => ({ mine, copy, words: samePhrase(heard, mine, other, copy) })))
      .filter(({ words }) => words.length > 0));
}

/** The value kept under `key`, found and kept the first time. */
function remembered<K extends object, V>(kept: { get(key: K): V | undefined; set(key: K, value: V): unknown }, key: K, find: () => V): V {
  const found = kept.get(key) ?? find();
  kept.set(key, found);
  return found;
}

/** The words two sentences share, when they are one phrase: a run of the same words at the same times.
 *  One lane may have heard more before it, and one more after it. When both have other words on the same
 *  side, they are two sentences, and nothing is shared. */
function samePhrase(heard: HeardRow, mine: Sentence, other: HeardRow, copy: Sentence): Copy[] {
  let longest: Copy[] = [];
  for (let i = mine.first; i <= mine.last; i++) for (let j = copy.first; j <= copy.last; j++) {
    const run: Copy[] = [];
    for (let k = 0; i + k <= mine.last && j + k <= copy.last; k++) {
      const [word, twin] = [heard.words[i + k], other.words[j + k]];
      if (!word || !twin) break;
      const apartMs = Math.abs(middle(word) - middle(twin));
      if (apartMs > SAME_WORD_MS || !isCopyOf(word.normalized, twin.normalized)) break;
      run.push({ mine: i + k, theirs: j + k, apartMs });
    }
    if (run.length > longest.length) longest = run;
  }
  const [start, end] = [longest[0], longest.at(-1)];
  if (!start || !end) return [];
  const isOther = (start.mine > mine.first && start.theirs > copy.first) || (end.mine < mine.last && end.theirs < copy.last);
  return isOther ? [] : longest;
}

/** The same word, the end or the beginning of it cut off, or one letter heard differently in a longer one. */
function isCopyOf(word: string, kept: string): boolean {
  if (word === kept) return true;
  if (/\p{N}/u.test(word + kept)) return false;
  if (word.length >= 4 && (kept.startsWith(word) || kept.endsWith(word))) return true;
  return Math.min(word.length, kept.length) >= 5 && isOneLetterOff(word, kept);
}

/** One letter replaced, missing or added. */
function isOneLetterOff(a: string, b: string): boolean {
  if (Math.abs(a.length - b.length) > 1) return false;
  let same = 0;
  while (same < Math.min(a.length, b.length) && a[same] === b[same]) same++;
  const [longer, shorter] = a.length >= b.length ? [a, b] : [b, a];
  return longer.slice(same + 1) === shorter.slice(a.length === b.length ? same + 1 : same);
}

/** From the first to the last word of a sentence. By the middle of a word: the service often begins a
 *  word early, in the pause before it. */
function spanOf({ words }: HeardRow, { first, last }: Sentence): Stretch {
  const placed = words.slice(first, last + 1).filter((word) => word !== undefined);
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
