/**
 * L2: the injected-backend seam without a backend's own process: what reaches the lane, what counts
 * as presence, and what a capture failure leaves on record. Run: npx tsx src/wiring/tests/meeting-backend.test.ts
 */
import { createActDispatch } from '../../orchestrator/act-dispatch.js';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { Frame } from '../../refusal/gate.js';
import type { BackendCapture, MeetingBackend } from '../../sources/port.js';
import { createBackendPipeline, neverJoins, pagelessControllers } from '../meeting-backend.js';
import { createOrchestrator } from '../../orchestrator/index.js';
import { noopActs, noopAloneness, noopPipeline } from '../../orchestrator/tests/test-doubles.js';
import type { Invocation, LifecycleEvent } from '../../config/index.js';
import type { BotPipeline } from '../../transcription/lane.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const quiet = () => { /* */ };

function harness(startCapture?: MeetingBackend['startCapture'], sound?: 'mix') {
  const mixed: number[] = [], hints: unknown[] = [];
  const gaps: unknown[] = [], ends: string[] = [];
  const fed: Array<[number, string | undefined]> = [], faults: unknown[] = [], order: string[] = [];
  let capture: BackendCapture | undefined;
  const engine = {
    async start() { order.push('engine-start'); }, async stop() { order.push('engine-stop'); },
    feedAudio: (channel: number, name: string | undefined) => { fed.push([channel, name]); },
    feedMixedAudio: (_pcm: Float32Array, tsMs: number) => { mixed.push(tsMs); },
    recordHint: (...hint: unknown[]) => { hints.push(hint); },
  } as unknown as BotPipeline;
  const activity = createRemoteAudioActivityTap();
  const backend = {
    name: 'other', sound, join: {} as MeetingBackend['join'], channelKey: String,
    startCapture: startCapture ?? (async (c: BackendCapture) => { capture = c; return async () => { order.push('capture-stop'); }; }),
  };
  const gate = createRefusalGate();
  const passed: Frame[] = [];
  gate.onPass((frame) => { passed.push(frame); });
  const pipeline = createBackendPipeline({ backend, engine, activity, gate, recordFault: (f) => faults.push(f), log: quiet,
    onGap: (g) => gaps.push(g), onEnded: (why) => ends.push(why) });
  return { gate, passed, fed, mixed, hints, faults, gaps, ends, order, activity, pipeline, capture: () => capture! };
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
  let asked = 0;
  const events: LifecycleEvent[] = [];
  const join = {
    async join() { asked++; return 'admitted' as const; }, onRemoval: () => () => { /* */ },
    async leave() { asked++; }, async withdraw() { asked++; },
  };
  const run = createOrchestrator({ platform: 'zoom', connectionId: 'c1' } as Invocation, {
    lifecycle: { emit: async (e: LifecycleEvent) => { events.push(e); } }, join: neverJoins(join), evidence: () => undefined,
    pipeline: noopPipeline(), acts: noopActs(), aloneness: noopAloneness(),
  } as never);
  run.stop('stopped', 'chat_not_readable');
  const ended = await run.run();
  const last = events[events.length - 1];
  check('stop words on a backend with no chat: it never asks to join', asked === 0, String(asked));
  check('and the meeting fails as stopped, saying why', ended.status === 'failed' && last.completion_reason === 'stopped'
    && last.failure_stage === 'joining' && last.reason === 'chat_not_readable', JSON.stringify(last));
}
{
  const reports: unknown[] = [], answers: unknown[] = [];
  const act = createActDispatch(pagelessControllers('other', { report: async (r) => { reports.push(r); }, answer: async (r) => { answers.push(r); } }, [], quiet));
  await act({ action: 'chat_send', text: 'hello', id: 'c1' } as never);
  await act({ action: 'speak', text: 'hello' } as never);
  check('speaking is answered as not supported', JSON.stringify(answers) === '[{"action":"speak","outcome":"not_supported"}]', JSON.stringify(answers));
  check('a chat send is answered as not posted', JSON.stringify(reports) === '[{"id":"c1","posted":false,"reason":"unsupported_platform"}]');
}
{
  const h = harness();
  await h.pipeline.start();
  const speech = () => new Float32Array(320).fill(0.2);
  h.capture().person({ channel: 1, key: 'p-1', name: 'Ada' });
  h.capture().audio(1, undefined, speech(), 1000);
  h.capture().person({ channel: 1, key: 'p-1', name: 'Ada L.' });
  h.capture().audio(1, undefined, speech(), 1020);
  h.capture().audio(1, 'Own name', speech(), 1040);
  check('a nameless frame takes the latest name of its person, and a frame\'s own name wins',
    h.fed.map(([, n]) => n).join() === 'Ada,Ada L.,Own name', JSON.stringify(h.fed));
  h.capture().gap({ channel: 1, fromMs: 1060, toMs: 2060, reason: 'connection_lost' });
  check('lost sound is a gap with its person',
    JSON.stringify(h.gaps) === '[{"speakerName":"Ada L.","startMs":1060,"endMs":2060,"reason":"connection_lost"}]', JSON.stringify(h.gaps));
  h.capture().ended('permission_withdrawn');
  h.capture().ended('meeting_ended');
  h.capture().audio(1, 'Ada', speech(), 2100);
  check('a withdrawn permission ends it once, on record, and nothing after it is heard',
    h.ends.join() === 'permission_withdrawn' && h.fed.length === 3
    && JSON.stringify(h.faults) === '[{"source":"capture","kind":"capture_fault","detail":"other: permission_withdrawn"}]');
  check('and the gate is closed for good, so speech not yet sent goes too', h.gate.closedFor === 'permission_withdrawn');
}
{
  const h = harness(undefined, 'mix');
  await h.pipeline.start();
  const speech = new Float32Array(320).fill(0.2);
  h.capture().mix(new Float32Array(320), 1000);
  h.capture().mix(speech, 1020);
  h.capture().speaking('Ada', 1020);
  h.capture().speaking('', 1030);
  h.capture().speaking('Ada', 1040, true);
  check('a mix goes to the mixed lane with its silence, and counts as presence',
    h.mixed.join() === '1000,1020' && h.fed.length === 0 && h.activity.snapshot().firstRemoteAudioAt !== undefined);
  check('a mix passes the gate as nobody\'s sound: no name and no key',
    JSON.stringify(h.passed.map((f) => [f.name, f.key, f.nameSource])) === '[[null,null,"inferred"],[null,null,"inferred"]]');
  check('who speaks is a hint; nobody is hinted without a name',
    JSON.stringify(h.hints) === '[["Ada",1020,null],["Ada",1040,true]]', JSON.stringify(h.hints));
  h.capture().audio(1, 'Ada', speech, 1060);
  h.capture().audio(1, 'Ada', speech, 1080);
  check('a mix is never taken as one person: refused, on record once', h.fed.length === 0
    && JSON.stringify(h.faults) === '[{"source":"capture","kind":"capture_fault","detail":"other: sound_not_as_declared"}]');
  h.capture().ended('meeting_ended');
  h.capture().mix(speech, 1100);
  h.capture().speaking('Ada', 1100);
  check('nothing after the end is heard', h.mixed.length === 2 && h.hints.length === 2);
}
{
  const h = harness(undefined, 'mix');
  await h.pipeline.start();
  h.capture().mix(new Float32Array(320).fill(0.2), 1000);
  h.gate.closeAll('participant_refused');
  h.capture().mix(new Float32Array(320).fill(0.2), 1020);
  check('a closed gate stops a mix before the lane', h.mixed.length === 1 && h.passed.length === 1);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmeeting-backend: all passed');
