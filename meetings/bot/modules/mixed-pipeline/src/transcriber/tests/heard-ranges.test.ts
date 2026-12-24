/**
 * The mixed lane's record of stretches a voice was heard in that got no text: one that a turn later sends is taken
 * back, and the record is bounded.
 *   npx tsx src/transcriber/tests/heard-ranges.test.ts
 */
import { SttRetry } from '../stt-retry.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const UNSENT = 'voice heard, too quiet to send', NO_TEXT = 'voice heard, no text kept';
const retry = () => new SttRetry({} as never, () => 0, () => {});

{
  const r = retry();
  r.recordHeard(0, 2000, UNSENT);
  r.recordHeard(5000, 7000, UNSENT);
  r.recordHeard(5000, 7000, NO_TEXT);
  (r as unknown as { takeBackUnsent?: (fromMs: number, reason: string) => void }).takeBackUnsent?.(6000, UNSENT);
  const left = r.missingRanges().map((m) => `${m.reason}@${m.startMs}`).sort();
  check('a quiet stretch a later turn reaches into is taken back; the others stay',
    left.join() === [`${NO_TEXT}@5000`, `${UNSENT}@0`].sort().join(), left.join());
}
{
  const r = retry();
  for (let i = 0; i < 3000; i++) r.recordHeard(i * 1000, i * 1000 + 500, NO_TEXT);
  check('the record of such stretches is bounded', r.missingRanges().length === 1000, String(r.missingRanges().length));
}

if (failed) { console.error(`\n❌ heard-ranges: ${failed} check(s) failed`); process.exit(1); }
console.log('✅ heard-ranges: taken back when sent, and bounded');
