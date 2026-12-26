/**
 * Which second answers left out words of the first, and which only wrote them differently.
 *   npx tsx src/pipeline/tests/lost-words.test.ts
 */
import { lostWords } from '../lost-words.js';

let failed = 0;
const check = (name: string, shown: string, answer: string, lost: string | undefined) => {
  const got = lostWords(shown, answer, 4);
  console.log(`  ${got === lost ? '✅' : '❌'} ${name}${got === lost ? '' : `  — ${JSON.stringify({ shown, answer, got })}`}`);
  if (got !== lost) failed++;
};
const kept = (name: string, shown: string, answer: string) => check(`no loss: ${name}`, shown, answer, undefined);
const loses = (name: string, shown: string, answer: string, lost: string) => check(`loss: ${name}`, shown, answer, lost);

loses('a phrase in the middle', 'We ship on Monday. But only if legal agrees. Then we tell the team.', 'We ship on Monday. Then we tell the team.', 'but only if legal agrees');
loses('a phrase at the start', 'Can you hear me now? Let us begin.', 'Let us begin.', 'can you hear me now');
loses('a phrase at the end', 'Let us begin. I will share my screen.', 'Let us begin.', 'i will share my screen');
loses('one stray word in the place of eight', 'Fine. I will send the contract over tomorrow morning. Bye now.', 'Fine. Okay. Bye now.', 'i will send the contract over tomorrow morning');
loses('spoken numbers', 'It is one two three four five in total', 'It is in total', 'one two three four five');
loses('Russian', 'Да, хорошо. Я тебе завтра всё пришлю. Пока.', 'Да, хорошо. Пока.', 'я тебе завтра всё пришлю');

kept('the same words in another dress', 'we ship on monday… but ONLY if legal agrees', 'We ship on Monday, but only if Legal agrees.');
kept('three words', 'Let us begin. You know what. Next.', 'Let us begin. Next.');
kept('words corrected one for one', 'the bell laps and I be em what sun laps', 'the Bell Labs and IBM Watson Labs');
kept('a rewording', 'I think that it is going to be late', "I think it's gonna be late");
kept('contractions', 'we do not think it is what they are after', "we don't think it's what they're after");
kept('an amount as digits', 'it costs four thousand dollars a month', 'it costs $4,000 a month');
kept('a long number as digits', 'we have one hundred and twenty three thousand four hundred and fifty six users', 'we have 123,456 users');
kept('a phone number as digits', 'call five five five one two three four now', 'call 5551234 now');
kept('a year and a share as digits', 'in nineteen ninety nine it was twenty five percent of sales', 'in 1999 it was 25% of sales');
kept('digits as words', 'it is 4,000 in 2024', 'it is four thousand in twenty twenty four');
kept('a stutter', 'we need to we need to we need to go home', 'We need to go home.');
kept('a loop', 'yes yes yes yes yes yes and no', 'yes and no');
kept('words added', 'let us begin', 'okay everyone let us begin with the first point');
kept('nothing shown', '', 'let us begin');

// Without spaces the letters are compared: a lost phrase is found, a changed spelling is not one.
loses('a Chinese phrase', '我们星期一发布。但是要法务同意才行。然后通知团队。', '我们星期一发布。然后通知团队。', '但 是 要 法 务 同 意 才 行');
kept('Chinese, a few letters corrected', '我们星期一发部但是要发务同意', '我们星期一发布，但是要法务同意。');
kept('Chinese, an amount as digits', '一共四千五百美元', '一共$4,500');
loses('a Japanese phrase', '始めましょう。画面を共有しますね。次です。', '始めましょう。次です。', '画 面 を 共 有 し ま す ね');
kept('Japanese, the long-vowel mark', '新しいサーバーのデータセンターです', '新しいサーバのデータセンタです');
kept('Japanese, kana for kanji', 'よろしくおねがいします', 'よろしくお願いします');
loses('a Thai phrase', 'สวัสดีครับ ผมจะส่งเอกสารพรุ่งนี้ ขอบคุณ', 'สวัสดีครับ ขอบคุณ', [...'ผมจะส่งเอกสารพรุ่งนี้'.matchAll(/\p{L}\p{M}*/gu)].map((m) => m[0]).join(' '));
kept('Thai, spaced differently', 'สวัสดี ครับ ผม จะ ส่ง เอกสาร', 'สวัสดีครับผมจะส่งเอกสาร');
kept('Korean, spaced differently', '내일 까지 보내 드릴 게요', '내일까지 보내드릴게요');

if (lostWords('a b c d e f g', 'a g', 6) !== undefined || lostWords('a b c d e f g', 'a g', 5) !== 'b c d e f') { console.log('  ❌ the least run is the one asked for'); failed++; }

if (failed) { console.error(`\n❌ lost-words: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ lost-words: a run left out is found, a correction is not taken for one');
