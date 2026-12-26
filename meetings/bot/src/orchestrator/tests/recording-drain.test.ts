/**
 * A recording whose chunks still wait on storage when the meeting ends reaches storage before the run ends.
 *
 * The run's end is followed by the process's exit, so whatever the recording still holds then is lost. Storage that
 * answers slowly at the end (a restart, a run of refusals the upload retries through) must not cost the recording its
 * last chunks and the signal that it is complete.
 * Run: npx tsx src/orchestrator/tests/recording-drain.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createOrchestrator } from '../index.js';
import { buildJoinEvidence } from '../../join/evidence.js';
import { createBotRecordingSink } from '../../recording/chunk-sink.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { JoinDriver, LifecycleSink } from '../ports.js';
import { noopActs, noopAloneness, noopPipeline } from './test-doubles.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function main(): Promise<void> {
  const inv = {
    platform: 'google_meet', meetingUrl: 'https://meet.google.com/abc-defg-hij', botName: 'B',
    redisUrl: 'redis://r:6379', connectionId: 'conn-drain', nativeMeetingId: 'abc-defg-hij',
  } as Invocation;

  // Storage is slow at the end: from chunk 2 on, each upload takes 20 s of retries before it lands.
  const stored: Array<{ seq: number; isFinal: boolean }> = [];
  const recording = createBotRecordingSink({
    inv,
    uploadChunk: async (seq, isFinal) => {
      if (seq >= 2) await sleep(20_000);
      stored.push({ seq, isFinal });
    },
  });

  const events: LifecycleEvent[] = [];
  const lifecycle: LifecycleSink = { async emit(e) { events.push(e); } };
  let end: () => void = () => {};
  const join: JoinDriver = {
    async join(report) { await report('active'); return 'admitted'; },
    onRemoval(cb) { end = cb; return () => {}; },
    async leave() {},
    async withdraw() {},
  };
  const o = createOrchestrator(inv, {
    evidence: buildJoinEvidence, lifecycle, join, pipeline: noopPipeline(), acts: noopActs(),
    aloneness: noopAloneness(), recording,
  });

  const key = 'google_meet/abc-defg-hij';
  const webm = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3]);
  const runP = o.run();
  await sleep(20);
  recording.chunk(key, 0, false, 'webm', webm, Date.now());
  recording.chunk(key, 1, false, 'webm', new Uint8Array([4, 5, 6]));
  recording.chunk(key, 2, false, 'webm', new Uint8Array([7, 8, 9]));
  await sleep(20);
  o.stop('stopped');
  await runP;

  const completed = events.find((e) => e.status === 'completed');
  check('the meeting completed', completed !== undefined, JSON.stringify(events.map((e) => e.status)));
  check('every chunk reached storage before the run ended', stored.some((c) => c.seq === 2),
    JSON.stringify(stored));
  check('so did the signal that the recording is complete', stored.some((c) => c.isFinal), JSON.stringify(stored));

  // Storage never answers, and the host stops the bot while it waits: the wait gives way to the report.
  {
    const evs: LifecycleEvent[] = [];
    const rec = createBotRecordingSink({
      inv, uploadChunk: async (seq) => { if (seq >= 1) await new Promise<void>(() => { /* storage never answers */ }); },
    });
    const o2 = createOrchestrator(inv, {
      evidence: buildJoinEvidence, lifecycle: { async emit(e) { evs.push(e); } }, join, pipeline: noopPipeline(),
      acts: noopActs(), aloneness: noopAloneness(), recording: rec,
    });
    const run2 = o2.run();
    await sleep(20);
    rec.chunk(key, 0, false, 'webm', webm, Date.now());
    rec.chunk(key, 1, false, 'webm', new Uint8Array([4, 5, 6]));
    o2.stop('stopped');
    await sleep(5_000);                   // waiting on storage
    const endBy = Date.now() + 28_000;
    o2.stopBy(endBy);
    await Promise.race([run2, sleep(120_000)]);
    const at = Date.now();
    check('a termination signal during the wait still gets `completed` out before its deadline',
      evs.some((e) => e.status === 'completed') && at <= endBy, `${at - endBy} ms after the deadline`);
  }

  if (failed) { console.error(`\n❌ recording drain: ${failed} check(s) FAILED.`); process.exit(1); }
  console.log('\n✅ recording drain: chunks that wait on storage at the end reach it before the run ends.');
  process.exit(0);
}

void main();
