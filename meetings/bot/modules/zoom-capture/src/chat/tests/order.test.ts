/**
 * Which lines of a list that shows only a part of itself are new: below what is known is new, above what stood there at
 * the first look is not, and the same words twice are two lines.
 */
import { createLineOrder, type ShownLine } from '../order.js';

let failed = 0;
const check = (name: string, got: string[], want: string): void => {
  const ok = got.join() === want;
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${got.join()}`}`);
  if (!ok) failed++;
};
const lines = (words: string): ShownLine[] => words.split(' ').filter(Boolean).map((key) => ({ key }));
const at = (from: number, words: string): ShownLine[] => lines(words).map((l, i) => ({ ...l, index: from + i }));
const after = (first: string, ...looks: string[]) => {
  const order = createLineOrder();
  order.firstLook(lines(first));
  let last: string[] = [];
  for (const l of looks) last = order.look(lines(l));
  return last;
};

check('a line below the known ones is new', after('a b', 'a b c'), 'known,known,new');
check('the first line of an empty chat is new', after('', 'a'), 'new');
check('the same words again are a new line', after('a stop', 'a stop stop'), 'known,known,new');
check('the same words again, when only they stood there', after('stop', 'stop stop'), 'known,new');
check('the same words again, with the first one out of sight', after('stop b c', 'b c stop'), 'known,known,new');
check('an old line that scrolls into view above is not new', after('b c', 'a b c'), 'standing,known,known');
check('several of them, one with words that stood there', after('b c', 'x y b c', 'y b c d'), 'known,known,known,new');
check('an old line above one that is as old, with new ones below', after('b', 'b n', 'stop b n'), 'standing,known,known');
check('a line that comes back into view is known', after('a b c', 'b c d', 'c d e', 'a b c'), 'known,known,known');
check('a line that comes in between new ones is new', after('a', 'a n p', 'a n o p'), 'known,known,new,known');
check('a deleted line makes nothing new', after('a b c d e', 'a c d e'), 'known,known,known,known');
check('nor does one deleted near the end', after('a b c d stop', 'a b c stop'), 'known,known,known,known');
check('a look with nothing in common is new', after('a b', 'x y'), 'new,new');
{
  const order = createLineOrder();
  order.firstLook(at(10, 'k l'));
  check('unless the list numbers it above', order.look(at(2, 'stop c')), 'standing,standing');
  check('or below', order.look(at(30, 'y z')), 'new,new');
}
{
  const order = createLineOrder(3);
  order.firstLook(lines('a'));
  order.look(lines('a b c d'));
  check('a line older than what is remembered is not new', order.look(lines('a b c d')), 'standing,known,known,known');
}
if (failed) { console.error(`\n❌ zoom chat order: ${failed} failed`); process.exit(1); }
console.log('\n✅ zoom chat order: all passed');
