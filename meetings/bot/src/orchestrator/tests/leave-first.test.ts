/**
 * A meeting that ends with no termination signal (a stop word, the time cap, a stop through the API, the call ended):
 * the bot stops listening and leaves at once, and only then waits for the words the speech service still owes. A
 * signal that comes during that wait cuts it to its budget. Under a signal the order stays: the engine first.
 *   npx tsx src/orchestrator/tests/leave-first.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { tearDown, type Deadline } from '../teardown.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function deadlineAt(): Deadline & { set(at: number): void } {
  let at: number | undefined;
  let moved = (): void => { /* */ };
  let next = new Promise<void>((r) => { moved = r; });
  return {
    at: () => at,
    moved: () => next,
    set(v: number) { at = v; const m = moved; next = new Promise<void>((r) => { moved = r; }); m(); },
  };
}

/** The engine's words come 60 s after the stop unless a budget cuts it. */
async function run(signalAt?: 'before' | 'during', never = false) {
  const t0 = Date.now();
  const steps: Array<[string, number]> = [];
  const mark = (s: string) => steps.push([s, Date.now() - t0]);
  let budgets: Array<number | undefined> = [];
  let finish: () => void = () => { /* */ };
  const owed = new Promise<void>((r) => { finish = r; });
  const timer = never ? undefined : setTimeout(() => { mark('words'); finish(); }, 60_000);
  const pipeline = {
    async start() { /* */ },
    async stopCapture() { mark('capture stopped'); },
    stop(budgetMs?: number) {
      budgets = [...budgets, budgetMs];
      if (budgetMs !== undefined) setTimeout(() => { clearTimeout(timer); mark('cut'); finish(); }, budgetMs);
      return owed;
    },
  };
  const join = { async leave() { await sleep(2_000); mark('left'); } } as never;
  const deadline = deadlineAt();
  if (signalAt === 'before') deadline.set(Date.now() + 30_000);
  if (signalAt === 'during') setTimeout(() => deadline.set(Date.now() + 30_000), 20_000);
  await tearDown({ join, pipeline } as never, { reason: 'stopped', pageDied: false, release() { /* */ } }, 'k', deadline);
  mark('done');
  return { steps, at: (s: string) => steps.find(([n]) => n === s)?.[1], budgets };
}

async function main(): Promise<void> {
  const plain = await run();
  check('no signal: the bot leaves within seconds', (plain.at('left') ?? Infinity) <= 10_000, JSON.stringify(plain.steps));
  check('no signal: it leaves after capture stopped', (plain.at('capture stopped') ?? Infinity) <= (plain.at('left') ?? -1), JSON.stringify(plain.steps));
  check('no signal: then the words owed still come', plain.at('words') !== undefined && (plain.at('done') ?? 0) >= (plain.at('words') ?? Infinity), JSON.stringify(plain.steps));

  const during = await run('during');
  check('a signal during the wait gives the running stop its budget', during.budgets.length === 2 && during.budgets[0] === undefined
    && typeof during.budgets[1] === 'number' && (during.at('done') ?? Infinity) < 50_000, JSON.stringify(during));
  check('after the leave, that budget keeps back only the report', (during.budgets[1] ?? 0) >= 25_000, JSON.stringify(during.budgets));

  const stuck = await run(undefined, true);
  check('a stop that outlives the 10 min bound is given a last budget, so what is owed is recorded as missing',
    stuck.budgets.length === 2 && typeof stuck.budgets[1] === 'number' && stuck.at('cut') !== undefined
    && (stuck.at('done') ?? Infinity) <= 610_000, JSON.stringify(stuck));

  const signalled = await run('before');
  check('under a signal the engine stops before the leave', (signalled.at('cut') ?? Infinity) <= (signalled.at('left') ?? -1), JSON.stringify(signalled.steps));

  if (failed) { console.log(`\n❌ leave-first: ${failed} check(s) failed`); process.exit(1); }
  console.log('\n✅ leave-first: with no signal the bot leaves first and the words owed come after');
  process.exit(0);
}

void main();
