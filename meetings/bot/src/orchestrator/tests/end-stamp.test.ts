/**
 * The end of a meeting is stamped with when the bot left the call, not when it reports: a slow speech service and a
 * slow store do not move it. A crashed page stamps when the end began; a leave that never settles, when its bound ran
 * out. The stamp is never before the admission and never after the report.
 *   npx tsx src/orchestrator/tests/end-stamp.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createOrchestrator } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { JoinDriver, LifecycleSink } from '../ports.js';
import { LEAVE_BOUND_MS } from '../teardown.js';
import { controlledAloneness, noopActs } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type How = 'asked to stop' | 'leave never settles' | 'page crashed' | 'engine first' | 'engine first, slow speech'
  | 'in call: stopped through the API' | 'in call: stop word' | 'in call: removed by the host';

async function meeting(how: How) {
  const inv = { platform: 'google_meet', meetingUrl: 'https://meet.example.test/a', botName: 'B', connectionId: 'conn-stamp',
    redisUrl: 'redis://unused:6379', nativeMeetingId: 'a' } as Invocation;
  const events: Array<LifecycleEvent & { at: number }> = [];
  const lifecycle: LifecycleSink = { async emit(e) { events.push({ ...e, at: Date.now() }); } };
  let leftAt = -1;
  let removed: () => void = () => { /* */ };
  let endBegan = -1;
  const join: JoinDriver = {
    async join(report) { await report('active'); return 'admitted'; },
    onRemoval(cb) { removed = cb; return () => {}; },
    async leave() {
      if (how === 'leave never settles') await new Promise(() => { /* never */ });
      await sleep(3_000); leftAt = Date.now();
    },
    async withdraw() {},
  };
  // The speech service answers what is owed 60 s after the stop; the store takes 80 s for the last chunks.
  const pipeline = {
    async start() { /* */ },
    ...(how.startsWith('engine first') || how.startsWith('in call') ? {} : { async stopCapture() { endBegan = endBegan < 0 ? Date.now() : endBegan; } }),
    // With a slow speech service the engine's words come 5 min after the stop.
    async stop(budgetMs?: number) { await sleep((how === 'engine first, slow speech' || how.startsWith('in call')) && budgetMs === undefined ? 300_000 : 60_000); },
  };
  const recording = { close: () => sleep(80_000) };
  let crash: ((text: string) => void) | undefined;
  let alone: () => void = () => { /* */ };
  const o = createOrchestrator(inv, {
    evidence: buildJoinEvidence, lifecycle, join, pipeline, acts: noopActs(), aloneness: controlledAloneness((f) => { alone = f; }),
    recording: recording as never,
  } as never);
  crash = o.crash;
  const runP = o.run();
  await sleep(5_000);
  const admittedAt = events.find((e) => e.status === 'active')?.at ?? 0;
  const stopAt = Date.now();
  if (how === 'page crashed' && crash) crash('page crashed');
  else if (how === 'engine first, slow speech') alone();
  else if (how === 'in call: removed by the host') removed();
  else if (how === 'in call: stop word') o.stop('stopped', 'stop word');
  else o.stop('stopped');
  await runP;
  const done = events.find((e) => e.status === 'completed');
  const stamp = done ? Date.parse(done.timestamp) : NaN;
  return { stamp, reported: done?.at ?? NaN, leftAt, stopAt, admittedAt, endBegan };
}

async function main(): Promise<void> {
  const asked = await meeting('asked to stop');
  check('asked to stop: the end is stamped when the leave settled', Math.abs(asked.stamp - asked.leftAt) <= 1_000, JSON.stringify(asked));
  check('asked to stop: a slow speech service and a slow store do not move it', asked.reported - asked.stamp >= 60_000, JSON.stringify(asked));

  const engineFirst = await meeting('engine first');
  check('a bot whose engine stops first: the end is stamped when its leave settled', Math.abs(engineFirst.stamp - engineFirst.leftAt) <= 1_000
    && engineFirst.reported - engineFirst.stamp >= 60_000, JSON.stringify(engineFirst));

  const never = await meeting('leave never settles');
  check('a leave that never settles: the end is stamped when its bound ran out', never.stamp - never.stopAt <= LEAVE_BOUND_MS + 1_000
    && never.reported - never.stamp >= 60_000, JSON.stringify(never));

  const slowInCall = await meeting('engine first, slow speech');
  check('a bot that waits in the call, left alone: with a slow speech service it leaves within 2 min', slowInCall.leftAt - slowInCall.stopAt <= 130_000,
    JSON.stringify(slowInCall));

  for (const how of ['in call: stopped through the API', 'in call: stop word', 'in call: removed by the host'] as const) {
    const m = await meeting(how);
    check(`${how}: with a slow speech service the bot leaves at once`, m.leftAt > 0 && m.leftAt - m.stopAt <= 10_000, JSON.stringify(m));
  }

  const crashed = await meeting('page crashed');
  check('a crashed page: the end is stamped when the end began', Math.abs(crashed.stamp - crashed.stopAt) <= 1_000
    && crashed.reported - crashed.stamp >= 60_000, JSON.stringify(crashed));

  for (const m of [asked, engineFirst, never, crashed]) {
    check('the stamp is never before the admission nor after the report', m.stamp >= m.admittedAt && m.stamp <= m.reported, JSON.stringify(m));
  }

  if (failed) { console.log(`\n❌ end-stamp: ${failed} check(s) failed`); process.exit(1); }
  console.log('\n✅ end-stamp: the end is stamped when the bot left the call');
  process.exit(0);
}

void main();
