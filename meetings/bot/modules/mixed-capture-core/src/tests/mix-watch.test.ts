/**
 * mix-watch — a chain that stands still is told from a quiet one, twice in a row before it counts,
 * and a replacement gets longer each time. Pure: an injected clock and plain objects.
 * Run: npx tsx src/mix-watch.test.ts
 */
import { createMixWatch } from '../index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : ` — ${detail}`}`); if (!cond) failed++; };

let t = 1000;
const ctx = (state = 'running') => ({ currentTime: 0, state }) as unknown as AudioContext & { currentTime: number };
const capture = (idle = 0) => ({ idle, idleMs() { return this.idle; }, state: () => 'running' });
const watch = () => createMixWatch({ now: () => t });
/** One rescan, 2 s later. A running context moves its clock along. */
const step = (w: ReturnType<typeof watch>, c: ReturnType<typeof ctx>, cap: ReturnType<typeof capture> | null, runs: boolean) => {
  t += 2000;
  if (runs) (c as { currentTime: number }).currentTime += 2;
  return w.check(c, cap);
};

{
  const w = watch(); const c = ctx(); const cap = capture();
  w.check(c, null);
  const seen = Array.from({ length: 50 }, () => step(w, c, cap, true).verdict);
  check('a running chain is never called stalled (nobody has to speak)', seen.every((v) => v === 'running'), seen.join());
}
{
  const w = watch(); const c = ctx('suspended'); const cap = capture();
  w.check(c, cap);
  const seen = Array.from({ length: 4 }, () => step(w, c, cap, false));
  check('a mix context that never starts is a stall within 8 s', seen.map((v) => v.verdict).join() === 'waiting,waiting,waiting,stalled', seen.map((v) => v.verdict).join());
  check('the verdict names the half and its state', seen[3].reason === 'mix_context' && seen[3].mixState === 'suspended', JSON.stringify(seen[3]));
}
{
  const w = watch(); const c = ctx(); const cap = capture();
  w.check(c, cap); step(w, c, cap, true);
  cap.idle = 5000;
  const first = step(w, c, cap, true);
  cap.idle = 7000;
  const second = step(w, c, cap, true);
  check('a capture that gets no callback is a stall even while the mix runs', first.verdict === 'waiting' && second.verdict === 'stalled' && second.reason === 'capture', JSON.stringify([first, second]));
}
{
  const w = watch(); const c = ctx(); const cap = capture();
  w.check(c, cap); step(w, c, cap, true);
  cap.idle = 9000;                             // the page's main thread was blocked
  const gap = step(w, c, cap, true);
  cap.idle = 100;
  check('one gap is not a stall', gap.verdict === 'waiting' && step(w, c, cap, true).verdict === 'running');
}
{
  const w = watch();
  const waits: number[] = [];
  for (let n = 0; n < 5; n++) {
    const c = ctx('suspended'); const from = t; w.check(c, null);
    while (step(w, c, null, false).verdict !== 'stalled') { /* next rescan */ }
    waits.push((t - from) / 1000); w.rebuilt();
  }
  check('each replacement waits longer, up to a limit', waits.every((x, i) => i === 0 || x >= waits[i - 1]) && waits[1] > waits[0] && waits[4] <= 36, waits.join());
  const c = ctx(); const cap = capture(); w.check(c, cap); step(w, c, cap, true);
  check('a chain that runs ends the count', w.rebuilds === 0);
}

if (failed) { console.log(`\n❌ mix-watch: ${failed} FAILED`); process.exit(1); }
console.log('\n✅ mix-watch: a dead chain is told from a quiet one.');
