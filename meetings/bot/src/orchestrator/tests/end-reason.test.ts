/**
 * end-reason — a terminal event keeps its own reason; what degraded the meeting adds its fields and gives the
 * reason only when the event has none.
 *
 *   tsx src/orchestrator/tests/end-reason.test.ts
 */
import { createLifecycleReporter } from '../lifecycle-reporter.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

const degraded = (): Record<string, unknown> => ({
  stt_fault: { kinds: [{ kind: 'http', count: 3 }], total: 3 },
  reason: 'stt_degraded: http×3',
});

function reporterWith(sent: LifecycleEvent[], withDegraded = true) {
  return createLifecycleReporter({ connectionId: 'c1' } as unknown as Invocation, {
    lifecycle: { emit: async (e: LifecycleEvent) => { sent.push(e); } },
    ...(withDegraded ? { degraded } : {}),
    now: () => '2026-12-25T00:00:00.000Z',
  });
}

{
  const sent: LifecycleEvent[] = [];
  const r = reporterWith(sent);
  await r.emit('active');
  await r.emit('failed', { failure_stage: 'active', completion_reason: 'join_failure', reason: 'Error: engine did not start', exit_code: 1 });
  const end = sent.at(-1)!;
  check('a failure keeps its own reason', end.reason === 'Error: engine did not start', String(end.reason));
  check('the degraded fields still ride along', (end as Record<string, unknown>).stt_fault !== undefined);
}
{
  const sent: LifecycleEvent[] = [];
  const r = reporterWith(sent);
  await r.emit('active');
  await r.emit('completed', { completion_reason: 'stopped', exit_code: 0, reason: 'chat_stop:bye' });
  check('a chat stop keeps its word', sent.at(-1)!.reason === 'chat_stop:bye', String(sent.at(-1)!.reason));
}
{
  const sent: LifecycleEvent[] = [];
  const r = reporterWith(sent);
  await r.emit('active');
  await r.emit('completed', { completion_reason: 'left_alone', exit_code: 0 });
  check('an end with no reason of its own carries the degraded summary', sent.at(-1)!.reason === 'stt_degraded: http×3', String(sent.at(-1)!.reason));
}
{
  const sent: LifecycleEvent[] = [];
  const r = reporterWith(sent, false);
  await r.emit('active');
  await r.emit('completed', { completion_reason: 'left_alone', exit_code: 0 });
  check('nothing degraded: no reason is made up', sent.at(-1)!.reason === undefined, String(sent.at(-1)!.reason));
}

{
  const sent: LifecycleEvent[] = [];
  const r = createLifecycleReporter({ connectionId: 'c1' } as unknown as Invocation, {
    lifecycle: { emit: async (e: LifecycleEvent) => { sent.push(e); } },
    degraded: () => ({ recording_fault: { stage: 'start' }, reason: 'recording_failed: the recorder could not start' }),
    now: () => '2026-12-25T00:00:00.000Z',
  });
  await r.emit('active');
  await r.emit('completed', { completion_reason: 'stopped', exit_code: 0, reason: 'chat_stop:bye' });
  const end = sent.at(-1)! as Record<string, unknown>;
  check('a chat stop keeps its word over the recording\'s reason', end.reason === 'chat_stop:bye', String(end.reason));
  check('the recording fault still rides along', end.recording_fault !== undefined);
}

if (failed) { console.error(`\n${failed} check(s) failed`); process.exit(1); }
console.log('\nall end-reason checks passed');
