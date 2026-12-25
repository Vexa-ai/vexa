/**
 * A speaker hint that arrives after the lane was disposed changes nothing: it is not recorded by the namer and does
 * not move the platform's verdict.
 *
 * Run: npx tsx src/transcriber/tests/hint-after-dispose.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const lane = await ChunkedTranscriber.create({
  language: 'en',
  transcribe: async () => ({ text: '', language: 'en', segments: [] }) as never,
  publish: () => {}, publishPending: () => {}, clearPending: () => {}, rename: () => {},
  makeSegmenter: async (): Promise<BoundarySource> => ({ appendFrame: async () => {}, reset: () => {} }),
  hintIsVerdict: true,
  log: () => {},
});
lane.recordHint('Alice', 'dom-active', 1000);
await lane.dispose();

const naming = (lane as any).naming;
let recorded = 0;
const record = naming.recordHint.bind(naming);
naming.recordHint = (...args: unknown[]) => { recorded++; return record(...args); };
const verdict = (lane as any).verdict;
lane.recordHint('Bob', 'dom-active', 5000);

check('a hint after dispose is not recorded', recorded === 0, String(recorded));
check('… and does not move the verdict', (lane as any).verdict === verdict, `${verdict} → ${(lane as any).verdict}`);

if (failed) { console.error(`\n❌ hint-after-dispose: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ hint-after-dispose: a late hint changes nothing');
process.exit(0);
