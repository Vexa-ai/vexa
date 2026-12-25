/**
 * A step on the way out that fails at once (the engine's stop, the recording's close) neither ends the bot before
 * its report nor goes unsaid: the report comes, and the log names the step once, with nothing of what failed.
 *   npx tsx src/orchestrator/tests/teardown-failures.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createOrchestrator } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import { controlledAloneness, noopActs } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const said: string[] = [];
const errorLog = console.error;
console.error = (...a: unknown[]) => { said.push(a.map(String).join(' ')); errorLog(...a); };

for (const leavesFirst of [true, false]) {
  said.length = 0;
  const events: LifecycleEvent[] = [];
  const inv = { platform: 'google_meet', meetingUrl: 'https://meet.example.test/f', botName: 'B', connectionId: `f-${leavesFirst}`,
    redisUrl: 'redis://unused:6379', nativeMeetingId: 'f' } as Invocation;
  const pipeline = {
    async start() { /* */ },
    stop: () => Promise.reject(new Error('secret words')),
    ...(leavesFirst ? { async stopCapture() { /* */ } } : {}),
  };
  const run = createOrchestrator(inv, {
    evidence: buildJoinEvidence, lifecycle: { async emit(e: LifecycleEvent) { events.push(e); } },
    join: { async join(report: (s: string) => Promise<void>) { await report('active'); return 'admitted'; }, onRemoval: () => () => {},
      async leave() { await sleep(2_000); }, async withdraw() {} },
    pipeline, acts: noopActs(), aloneness: controlledAloneness(() => {}),
    recording: { close: () => Promise.reject(new Error('secret chunk')) },
  } as never);
  const done = run.run();
  await sleep(1_000);
  run.stop('stopped');
  await done;
  const way = leavesFirst ? 'leaving first' : 'engine first';
  check(`${way}: the report comes`, events[events.length - 1]?.status === 'completed', JSON.stringify(events.map((e) => e.status)));
  const lines = said.filter((l) => l.includes('teardown:'));
  check(`${way}: each failed step is said once, by name`, lines.filter((l) => l.includes('the engine stop failed')).length === 1
    && lines.filter((l) => l.includes('the recording close failed')).length === 1, JSON.stringify(lines));
  check(`${way}: and nothing of what failed`, !said.some((l) => l.includes('secret')), JSON.stringify(said));
}

console.error = errorLog;
console.log(failed ? `\n❌ ${failed} failed` : '\n✅ all passed');
process.exit(failed ? 1 : 0);
