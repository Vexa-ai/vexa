/**
 * Whether a second recognition of the same audio left out words that the first one wrote.
 *
 * The two texts are aligned on the words they share (longest common subsequence). Between two shared
 * words the first text may hold a run of words the second one does not: a correction when other words
 * stand in its place, a loss when nothing does, or far fewer.
 */

/** A letter of a script written without spaces: there a letter is compared, not a word. */
const UNSPACED = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}ー\p{Script=Thai}\p{Script=Lao}\p{Script=Khmer}\p{Script=Myanmar}]/u;
/** One such letter with its marks; a number; a word of any other script; a sign that is read aloud. */
const TOKEN = new RegExp(`${UNSPACED.source}\\p{M}*|\\p{N}+|(?:(?!${UNSPACED.source})[\\p{L}\\p{M}])+|[%\\p{Sc}]`, 'gu');
/** Two letters of an unspaced script count as one word. */
const UNSPACED_WORDS = 0.5;
/** A digit can stand for up to this many spoken words: "99" is "ninety nine", "$4,000" is "four thousand dollars". */
const WORDS_PER_DIGIT = 2;

const tokensOf = (text: string): string[] =>
  text.normalize('NFKC').toLowerCase().replace(/['’]/gu, '').replace(/(\p{N})[.,:](?=\p{N})/gu, '$1').match(TOKEN) ?? [];

const wordsIn = (tokens: string[], perDigit: number): number => tokens.reduce((sum, t) =>
  sum + (UNSPACED.test(t) ? UNSPACED_WORDS : /^\p{N}/u.test(t) ? Math.max(1, [...t].length * perDigit) : 1), 0);

/** Whether tokens[from, to) only say again what stands right beside them, as a stutter or a loop does. */
function repeatsItsNeighbour(tokens: string[], from: number, to: number): boolean {
  for (let period = 1; period <= to - from; period++) {
    let after = to + period <= tokens.length, before = from - period >= 0;
    for (let k = from; k < to && (after || before); k++) {
      after &&= tokens[k] === tokens[k + period];
      before &&= tokens[k] === tokens[k - period];
    }
    if (after || before) return true;
  }
  return false;
}

/** The first run of at least `minWords` consecutive words of `shown` that `answer` leaves out, or
 *  undefined when it holds them all. What stands in the run's place must be `minWords` shorter and under
 *  half as long, so rewording, and words written as digits, are no loss. */
export function lostWords(shown: string, answer: string, minWords: number): string | undefined {
  const a = tokensOf(shown), b = tokensOf(answer);
  // common[i][j]: the length of the longest common subsequence of a[i..] and b[j..].
  const common = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) common[i][j] = a[i] === b[j] ? common[i + 1][j + 1] + 1 : Math.max(common[i + 1][j], common[i][j + 1]);
  }
  for (let i = 0, j = 0; i < a.length;) {
    const from = i, instead = j;
    while (i < a.length && !(j < b.length && a[i] === b[j])) {
      if (j < b.length && common[i][j + 1] >= common[i + 1][j]) j++; else i++;
    }
    const lost = wordsIn(a.slice(from, i), 0), left = wordsIn(b.slice(instead, j), WORDS_PER_DIGIT);
    if (lost - left >= minWords && left < lost / 2 && !repeatsItsNeighbour(a, from, i)) return a.slice(from, i).join(' ');
    i++; j++;
  }
  return undefined;
}
