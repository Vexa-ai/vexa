/**
 * L2: the injected-backend seam without a backend's own process: what reaches the lane, what counts
 * as presence, and what a capture failure leaves on record. Run: npx tsx src/wiring/tests/meeting-backend.test.ts
 */
import { createActDispatch } from '../../orchestrator/act-dispatch.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import { createBackendPipeline, pagelessControllers, type BackendCapture, type MeetingBackend } from '../meeting-backend.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BotPipeline } from '../../transcription/lane.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const quiet = () => { /* */ };

function harness(startCapture?: MeetingBackend['startCapture']) {
  const fed: Array<[number, string | undefined]> = [], faults: unknown[] = [], order: string[] = [];
  let capture: BackendCapture | undefined;
  const engine = {
    async start() { order.push('engine-start'); }, async stop() { order.push('engine-stop'); },
    feedAudio: (channel: number, name: string | undefined) => { fed.push([channel, name]); },
  } as unknown as BotPipeline;
  const activity = createRemoteAudioActivityTap();
  const backend = {
    name: 'other', join: {} as MeetingBackend['join'], channelKey: String,
    startCapture: startCapture ?? (async (c: BackendCapture) => { capture = c; return async () => { order.push('capture-stop'); }; }),
  };
  const gate = createRefusalGate();
  const pipeline = createBackendPipeline({ backend, engine, activity, gate, recordFault: (f) => faults.push(f), log: quiet });
  return { gate, fed, faults, order, activity, pipeline, capture: () => capture! };
}

{
  const h = harness();
  await h.pipeline.start();
  check('capture attached: the silence window can run', h.activity.snapshot().available === true);
  h.capture().audio(1, 'Ada', new Float32Array(320), 1000);
  check('digital silence is not fed', h.fed.length === 0);
  h.capture().audio(1, 'Ada', new Float32Array(320).fill(0.002), 1020);
  check('a quiet frame is fed and is nobody\'s presence', h.fed.length === 1 && h.activity.snapshot().firstRemoteAudioAt === undefined);
  h.capture().audio(2, undefined, new Float32Array(320).fill(-0.2), 1040);
  check('speech is fed on its channel and counts as presence',
    h.fed[1][0] === 2 && h.fed[1][1] === undefined && h.activity.snapshot().firstRemoteAudioAt !== undefined);
  await h.pipeline.stop();
  check('capture stops before the lane flushes', h.order.join() === 'engine-start,capture-stop,engine-stop', h.order.join());
}
{
  const h = harness();
  await h.pipeline.start();
  const heard: unknown[] = [];
  h.gate.onPass((f) => heard.push([f.name, f.key, f.nameSource]));
  h.capture().audio(3, 'Ada', new Float32Array(320).fill(0.2), 1000);
  check('another reader of the gate gets the platform\'s name and key', JSON.stringify(heard) === '[["Ada","3","platform"]]', JSON.stringify(heard));
  h.gate.closeAll('participant_refused');
  h.capture().audio(3, 'Ada', new Float32Array(320).fill(0.2), 1020);
  check('a closed gate stops sound before the lane and before every other reader', h.fed.length === 1 && heard.length === 1);
}
{
  const h = harness();
  await h.pipeline.start();
  h.capture().fault('permission_timeout');
  check('a capture failure is recorded, typed', JSON.stringify(h.faults) === '[{"source":"capture","kind":"capture_fault","detail":"other: permission_timeout"}]');
  check('and the silence window still ends the meeting', h.activity.snapshot().available === true);
}
{
  const h = harness(async () => { throw new Error('private detail'); });
  await h.pipeline.start();
  check('a capture that cannot start never throws out of start, and its text is not recorded',
    JSON.stringify(h.faults) === '[{"source":"capture","kind":"capture_fault","detail":"other: capture_start_failed"}]');
}
{
  const reports: unknown[] = [], answers: unknown[] = [];
  const act = createActDispatch(pagelessControllers('other', { report: async (r) => { reports.push(r); }, answer: async (r) => { answers.push(r); } }, [], quiet));
  await act({ action: 'chat_send', text: 'hello', id: 'c1' } as never);
  await act({ action: 'speak', text: 'hello' } as never);
  check('speaking is answered as not supported', JSON.stringify(answers) === '[{"action":"speak","outcome":"not_supported"}]', JSON.stringify(answers));
  check('a chat send is answered as not posted', JSON.stringify(reports) === '[{"id":"c1","posted":false,"reason":"unsupported_platform"}]');
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmeeting-backend: all passed');
