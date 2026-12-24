/**
 * A stop with a budget leaves the engine part of it, however long taking down what feeds the engine takes.
 *
 * The engine records what it could not transcribe in time as missing only when it is asked to stop. A recording
 * that is still sending (the video) must not use up the whole budget before that, in a meeting, a call or a voice
 * note alike.
 * Run: npx tsx src/orchestrator/tests/stop-budget-share.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createLivePipeline } from '../../transcription/live-pipeline.js';
import { createCallPipeline } from '../call/session.js';
import { createVoiceNotePipeline } from '../../recording/voice-note.js';
import type { Pipeline } from '../ports.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const never = (): Promise<void> => new Promise<void>(() => { /* still sending */ });

/** An engine that notes the budget it is given and when. */
const engine = () => {
  const e = { started: 0, budget: undefined as number | undefined, stoppedAt: undefined as number | undefined,
    async start() { e.started++; },
    async stop(budgetMs?: number) { e.budget = budgetMs; e.stoppedAt = Date.now(); } };
  return e;
};

async function stopWithin(name: string, make: (eng: Pipeline) => Pipeline): Promise<void> {
  const eng = engine();
  const p = make(eng);
  await p.start();
  const t0 = Date.now();
  await p.stop(16_000);
  const took = Date.now() - t0;
  check(`${name}: the engine is asked to stop while the feed still hangs`, eng.stoppedAt !== undefined
    && eng.stoppedAt - t0 <= 8_100, JSON.stringify({ stoppedAfter: eng.stoppedAt === undefined ? null : eng.stoppedAt - t0 }));
  check(`${name}: the engine gets what is left of the budget`, eng.budget !== undefined && eng.budget >= 7_900
    && eng.budget <= 8_000, String(eng.budget));
  check(`${name}: the stop ends inside the budget`, took <= 16_100, `${took} ms`);
}

async function main(): Promise<void> {
  // A stop that never ends would leave nothing for the process to wait on, and it would exit as if it had passed.
  setTimeout(() => { console.error('❌ a stop never ended'); process.exit(1); }, 60_000);
  await stopWithin('meeting', (eng) => createLivePipeline({
    startCapture: async () => async () => {},
    startRecording: async () => never,          // the recording's stop is still sending
    engine: eng, onFault: () => {},
  }));
  await stopWithin('call', (eng) => createCallPipeline({ source: { async start() {}, stop: never }, engine: eng }));
  await stopWithin('voice note', (eng) => createVoiceNotePipeline({ source: { start() {}, stop: never }, engine: eng }));

  if (failed) { console.error(`\n❌ stop budget share: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ stop budget share: the engine always gets part of a stop\'s budget.');
  process.exit(0);
}

void main();
