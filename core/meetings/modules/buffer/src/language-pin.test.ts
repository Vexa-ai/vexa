/** npx tsx src/language-pin.test.ts */
import { LanguagePin } from './language-pin.js';
let failed = 0;
const check = (name: string, ok: boolean, detail?: unknown) => { console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`); if (!ok) failed++; };
let now = 0;
const make = (recheckMs = 60_000) => new LanguagePin({ recheckMs, now: () => now });
const en = { text: 'good morning everyone', language: 'en' }, ja = { text: 'おはようございます皆さん', language: 'ja' };

let p = make();
check('no hint before anything is known', p.hint('a') === undefined);
p.observe('a', en, false);
check('one answer does not pin', p.hint('a') === undefined);
p.observe('a', en, false);
check('two agreeing answers pin', p.hint('a') === 'en');
check('speakers are separate', p.hint('b') === undefined);
p.observe('a', { text: 'yes', language: 'de' }, false); p.observe('a', { ...ja, language_probability: 0.4 }, false); p.observe('a', { text: 'one two three', language: 'unknown' }, false);
check('short, unsure and undetected answers change nothing', p.hint('a') === 'en');
p.observe('a', ja, true); p.observe('a', ja, true);
check('an answer to a hinted request never moves the pin', p.hint('a') === 'en');
now += 60_000;
check('after the recheck interval one request detects again', p.hint('a') === undefined);
check('the requests beside it keep the hint', p.hint('a') === 'en');
p.observe('a', en, false);
check('the same language keeps the pin', p.hint('a') === 'en');
now += 60_000; p.hint('a'); p.observe('a', ja, false);
check('one different answer lets the next request detect too', p.hint('a') === undefined);
p.observe('a', ja, false);
check('a second one moves the pin, in a script without spaces', p.hint('a') === 'ja');
now += 60_000; p.hint('a'); p.observe('a', en, false); p.observe('a', ja, false);
check('a single odd answer does not move it', p.hint('a') === 'ja');
p = make(0); p.observe('a', en, false); p.observe('a', en, false); now += 1e9;
check('recheckMs 0 never detects again', p.hint('a') === 'en');
if (failed) { console.error(`❌ language-pin: ${failed} failed`); process.exit(1); }
console.log('✅ language-pin: all checks passed');
