/**
 * A stop that lands after the join was admitted, but before `active` is reported, still takes the bot out.
 *
 * The join phase races the join against the stop. Once the join has won with `admitted`, the bot waits for its
 * earlier reports to be sent before it reports `active`; a `leave` heard in that gap must end the session, or the
 * bot stays in a meeting its user said no to.
 * Run: npx tsx src/orchestrator/tests/stop-after-admission.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createOrchestrator, type MeetingResult } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { Act, BotStatus, LifecycleEvent } from '../../config/index.js';
import type { ActsSource, JoinDriver, LifecycleSink, Pipeline } from '../ports.js';
import { noopAloneness } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};

async function main(): Promise<void> {
  const events: LifecycleEvent[] = [];
  let open: () => void = () => {};
  const gate = new Promise<void>((r) => { open = r; });
  const lifecycle: LifecycleSink = {
    async emit(e) {
      if (e.status === 'awaiting_admission') await gate;   // the waiting-room report is still on its way
      events.push(e);
    },
  };
  let left = 0;
  const join: JoinDriver = {
    async join(report) { void report('awaiting_admission'); return 'admitted'; },
    onRemoval() { return () => {}; },
    async leave() { left++; },
    async withdraw() {},
  };
  let captureStarted = 0;
  const pipeline: Pipeline = { async start() { captureStarted++; }, async stop() {} };
  let fireLeave: (a: Act) => void = () => {};
  const acts: ActsSource = { subscribe(handler) { fireLeave = (a) => void handler(a); return () => {}; } };

  const o = createOrchestrator(
    { platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'B',
      redisUrl: 'redis://r:6379', connectionId: 'sess-uid', nativeMeetingId: 'abc-defg-hij' },
    { evidence: buildJoinEvidence, lifecycle, join, pipeline, acts, aloneness: noopAloneness() },
  );
  const runP = o.run();
  await new Promise((r) => setTimeout(r, 10));   // the join is admitted; `active` waits behind the lobby report
  fireLeave({ action: 'leave' });
  open();

  const res = await Promise.race<MeetingResult>([
    runP,
    new Promise<MeetingResult>((r) => setTimeout(() => r({ exitCode: -1, status: 'active' as BotStatus }), 500)),
  ]);
  const end = events[events.length - 1];
  check('a leave between admission and `active` ends the run', res.status === 'completed', JSON.stringify(res));
  check('the end is the user\'s stop', end?.status === 'completed' && end?.completion_reason === 'stopped', JSON.stringify(end));
  check('the bot left the meeting', left === 1, `left=${left}`);
  check('nothing was captured: the pipeline never started', captureStarted === 0, `started=${captureStarted}`);
  const order = events.map((e) => e.status).join(',');
  check('`active` is reported before `completed`', order.endsWith('active,completed'), order);

  if (failed) { console.error(`\n❌ stop after admission: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ stop after admission: a leave heard before `active` is reported takes the bot out.');
  process.exit(0);
}

void main();
