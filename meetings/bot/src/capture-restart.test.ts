/**
 * The deaf-capture repair reaches the frame the capture runs in, past frames that reject or never
 * answer. Drives the shipped restartMixedCapture over stub frames.
 *
 * Run: npx tsx src/capture-restart.test.ts
 */
import { restartMixedCapture } from './capture-bridge.js';

const g = globalThis as any;
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const mixed = () => {
  const frame = {
    stopped: 0,
    async evaluate(fn: (arg: unknown) => unknown, arg: unknown) {
      g.__vexaMixRescan = 1;
      g.__vexaMixedCapture = { stop: () => { frame.stopped++; } };
      try { return await fn(arg); } finally { delete g.__vexaMixRescan; delete g.__vexaMixedCapture; }
    },
  };
  return frame;
};
const other = { evaluate: async (fn: (arg: unknown) => unknown, arg: unknown) => fn(arg) };
const detached = { evaluate: async () => { throw new Error('frame was detached'); } };
const hung = { evaluate: () => new Promise(() => { /* a document that never loads */ }) };
const pageWith = (...children: unknown[]) => {
  const page: any = { ...other, mainFrame: () => page, frames: () => [page, ...children] };
  return page;
};

const capture = mixed();
const started = Date.now();
const requested = await restartMixedCapture(pageWith(detached, hung, hung, capture));
check('behind a detached frame and two that never answer → restarted', requested && capture.stopped === 1, `${requested} ${capture.stopped}`);
check('and they are waited for together', Date.now() - started < 2000, `${Date.now() - started} ms`);
check('no mixed capture anywhere → not requested', !(await restartMixedCapture(pageWith(other, hung))));

if (failed) { console.error(`\n❌ capture-restart: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ capture-restart: all checks passed');
process.exit(0);
