/**
 * Watching the speech service for the stop changes nothing the lane sees: the per-channel lane still reads the client's
 * back-pressure, so it holds back while an overloaded service is being waited out. And a request the client holds back
 * is not read as one the service holds.
 *   npx tsx src/transcription/tests/stt-activity.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { createBotPipeline } from '../bot-pipeline.js';
import { SttActivity } from '../stop-budget.js';
import type { Invocation } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const quiet = console.log;
console.log = ((log) => (...a: unknown[]) => { if (/✅|❌/.test(String(a[0]))) log(...a); })(console.log);
console.warn = () => { /* the lanes' own lines */ };
console.error = () => { /* the lanes' own lines */ };

const SR = 16000, FRAME = 1600;
function speech(samples: number): Float32Array {
  let phase = 0;
  return new Float32Array(samples).map((_, n) => {
    const t = n / SR;
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return 0.1 * Math.max(0, Math.sin(2 * Math.PI * 4 * t)) * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  });
}

/** Ten seconds of one speaker on Google Meet; how many requests reach the speech service. */
async function requestsWhile(backingOff: boolean): Promise<number> {
  let requests = 0;
  const transcribe = Object.assign(async (pcm: Float32Array) => {
    requests++;
    const duration = pcm.length / SR;
    return { text: 'words', language: 'en', language_probability: 1, duration,
      segments: [{ start: 0, end: duration, text: 'words', avg_logprob: -0.2, no_speech_prob: 0.01 }] };
  }, { sttPressure: { backingOff: () => backingOff, lastBackoffEndMs: () => 0 } });
  const inv = { platform: 'google_meet', meetingUrl: 'https://meet.example.test/a', botName: 'Vexa', redisUrl: 'redis://none',
    transcribeEnabled: true, transcriptionServiceUrl: 'http://stt.example.test' } as Invocation;
  const engine = createBotPipeline(inv, { async publish() { /* */ }, async retract() { /* */ } }, { transcribe: transcribe as never });
  await engine.start();
  const voice = speech(10 * SR);
  const t0 = Date.now();
  for (let i = 0; i < voice.length; i += FRAME) {
    const at = t0 + (i / SR) * 1000;
    engine.feedAudio(0, 'Ada', voice.slice(i, i + FRAME), at);
    await sleep(Math.max(0, at + 100 - Date.now()));
  }
  const sent = requests;
  await engine.stop(1_000);
  return sent;
}

async function main(): Promise<void> {
  const pressure = { backingOff: () => false, lastBackoffEndMs: () => 0 };
  const watched = new SttActivity().watch(Object.assign(async () => ({ text: '', language: 'en', segments: [] }) as never, { sttPressure: pressure })) as { sttPressure?: unknown };
  check('the watched call carries the client\'s back-pressure', watched.sttPressure === pressure);

  const free = await requestsWhile(false);
  const held = await requestsWhile(true);
  check('the per-channel lane sends less while the client backs off', held < free, `backing off ${held}, free ${free}`);

  // A request the client held back for 80 s, then sent: 30 s after the hold it is on its way, not held past 90 s.
  let holdEnd = 0;
  const stt = new SttActivity(90_000);
  const call = stt.watch(Object.assign(() => new Promise<never>(() => { /* answered later */ }),
    { sttPressure: { backingOff: () => false, lastBackoffEndMs: () => holdEnd } }) as never);
  void call(new Float32Array(1), undefined as never, undefined as never, undefined as never);
  await sleep(80_000); holdEnd = Date.now(); await sleep(30_000);
  check('time the client held a request back is not counted against the service', stt.answering(0));
  await sleep(61_000);
  check('a request the service holds past the ceiling is not on its way', !stt.answering(0));

  // A client that never stops holding back from an overloaded service: one hold more, then the request is lost.
  const stuck = new SttActivity(90_000);
  const stuckCall = stuck.watch(Object.assign(() => new Promise<never>(() => { /* never sent */ }),
    { sttPressure: { backingOff: () => true, lastBackoffEndMs: () => 0 } }) as never);
  void stuckCall(new Float32Array(1), undefined as never, undefined as never, undefined as never);
  await sleep(150_000);
  check('a request the client holds back is on its way for the ceiling and one hold', stuck.answering(0));
  await sleep(61_000);
  check('a client that keeps holding back past them leaves nothing on its way', !stuck.answering(0));

  if (failed) { quiet(`\n❌ stt-activity: ${failed} check(s) failed`); process.exit(1); }
  quiet('\n✅ stt-activity: the stop watches the speech service without hiding its back-pressure');
  process.exit(0);
}

void main();
