/**
 * Where a window repeats the end of what was confirmed, the repeat is cut from its text and its words by the same
 * count of tokens, so each word at the join is published once: none is said twice and none is lost.
 *
 * Run: npx tsx src/transcriber/tests/repeat-join.test.ts
 */
import { ConfirmLoop } from '../confirm-loop.js';
import type { TimedText } from '../output-gates.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

/** The confirm loop's cut of a repeat, after `confirmed` was published. */
function cut(confirmed: string, text: string, words?: string[]): TimedText[] {
  const loop = Object.assign(Object.create(ConfirmLoop.prototype), {
    confirmedTail: confirmed, confirmedToMs: 10_000, settings: { repeatReachMs: 2000 }, log: () => {},
  });
  const heard: TimedText[] = [{
    text, startMs: 10_000, endMs: 12_000, language: 'en', relEnd: 2,
    words: words?.map((word, i) => ({ word, start: i * 0.3, end: i * 0.3 + 0.25, probability: 0.9 })),
  }];
  (loop as any).dropRepeat(heard, 10_000);
  return heard;
}

{
  const [first] = cut('please send the e-mail', 'the e-mail to Bob', [' the', ' e-mail', ' to', ' Bob']);
  check('a repeat with a hyphenated word loses no word after it', first?.text === 'to Bob', JSON.stringify(first?.text));
  check('… and its words are cut the same way', first?.words?.map((w) => w.word.trim()).join(' ') === 'to Bob',
    JSON.stringify(first?.words?.map((w) => w.word)));
}
{
  const [first] = cut('we will send the report', 'send — the report today', [' send', ' —', ' the', ' report', ' today']);
  check('a repeat with a dash between its words says no word twice', first?.text === 'today', JSON.stringify(first?.text));
  check('… and its words are cut the same way', first?.words?.map((w) => w.word.trim()).join(' ') === 'today',
    JSON.stringify(first?.words?.map((w) => w.word)));
}
{
  const [first] = cut('so we met on Monday', 'met on Monday, and agreed', [' met', ' on', ' Monday,', ' and', ' agreed']);
  check('a plain repeat is cut as before', first?.text === 'and agreed', JSON.stringify(first?.text));
}
{
  const [first] = cut('the total comes to', 'the total comes to $500 a month', [' the', ' total', ' comes', ' to', ' $500', ' a', ' month']);
  check('a symbol that starts the next word is kept', first?.text === '$500 a month', JSON.stringify(first?.text));
  check('… and its words match the text', first?.words?.map((w) => w.word.trim()).join(' ') === '$500 a month',
    JSON.stringify(first?.words?.map((w) => w.word)));
}
{
  const [first] = cut('好的，我们明天，见面', '好的，我们明天，见面，再说', ['好', '的', '，', '我们', '明天', '，', '见面', '，', '再说']);
  check('text without spaces is cut where its words are', first?.text === '再说', JSON.stringify(first?.text));
  check('… and its words are cut the same way', first?.words?.map((w) => w.word).join('') === '再说',
    JSON.stringify(first?.words?.map((w) => w.word)));
}

if (failed) { console.error(`\n❌ repeat-join: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ repeat-join: a repeat is cut from text and words by the same tokens');
process.exit(0);
