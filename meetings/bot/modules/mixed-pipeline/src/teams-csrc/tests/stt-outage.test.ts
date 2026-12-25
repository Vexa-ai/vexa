/**
 * Regression — on the Teams lane an STT failure never costs the window's audio. A failed request
 * used to be answered as an empty transcript, so a 60 s outage lost every window sent during it
 * (harness: coverage 0.58 under outage60). The request is now kept and sent again with backoff, and
 * dispose retries until its final-pass deadline.
 *   tsx src/teams-stt-outage.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { TeamsCsrcGmeetPipeline, type TeamsCsrcTranscriptSegment } from '../pipeline.js';
import { SttOutagePolicy } from '../stt-outage.js';

let failed = 0;
const check = (name: string, condition: boolean, detail = ''): void => {
  console.log(`  ${condition ? '✅' : '❌'} ${name}${condition ? '' : ` — ${detail}`}`);
  if (!condition) failed++;
};

async function run(outageCalls: number, finalPassMs?: number) {
  let now = 0, calls = 0;
  const segments: TeamsCsrcTranscriptSegment[] = [];
  const errors: unknown[] = [];
  const pipeline = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0, onsetGapMs: 1000,
    buffer: { scheduleSubmissions: false, now: () => now, silenceRmsThreshold: 0 },
    sttRetryBaseMs: 20, sttRetryMaxMs: 40, finalPassMs: finalPassMs ?? 2000,
    onSegment: (s) => segments.push(s),
    onError: (e) => errors.push(e),
    transcribe: async () => {
      calls++;
      if (calls <= outageCalls) throw Object.assign(new Error('stt unavailable'), { kind: 'unavailable' });
      return { text: 'recovered words here', language: 'en', duration: 4, segments: [{ text: 'recovered words here', start: 0, end: 3.9 } as never] };
    },
  });
  pipeline.recordTransportEvent({ csrc: 201, active: true, tMs: 0 });
  for (let i = 0; i < 8; i++) { now = i * 500; pipeline.feedMixedAudio(new Float32Array(8000).fill(0.1), now); }
  now = 4000;
  // Not awaited: the request keeps retrying through the outage; dispose's final pass bounds it.
  void pipeline.requestTranscription(201, true);
  await new Promise((r) => setTimeout(r, 100));
  await pipeline.dispose();
  return { segments, errors, calls, missing: (pipeline as any).missingRanges?.() ?? [] };
}

{
  const r = await run(3);
  const text = r.segments.filter((s) => s.completed).map((s) => s.text).join(' ');
  check('a window sent during an outage is transcribed once STT answers again', text.includes('recovered words here'), JSON.stringify(r.segments));
  check('each failure is still reported', r.errors.length === 3, String(r.errors.length));
  check('a recovered window is not recorded as missing', r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const t0 = Date.now();
  const r = await run(1_000_000, 300);
  check('an STT that never recovers ends at the final-pass deadline', Date.now() - t0 < 3000, `${Date.now() - t0} ms`);
  check('and publishes nothing invented', r.segments.filter((s) => s.completed && s.text).length === 0, JSON.stringify(r.segments));
  check('the given-up window is recorded as a missing range with its fault',
    r.missing.length >= 1 && r.missing.every((m: any) => m.endMs > m.startMs && /unavailable/.test(m.reason)), JSON.stringify(r.missing));
}

// ── a retry that sleeps when the meeting ends ──
async function stopWhileWaiting(speechToText: () => Promise<unknown>, sources = [201]) {
  const segments: TeamsCsrcTranscriptSegment[] = [];
  let now = 0, calls = 0;
  const pipeline = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0,
    buffer: { scheduleSubmissions: false, now: () => now, silenceRmsThreshold: 0 },
    sttRetryBaseMs: 60_000, sttRetryMaxMs: 60_000, finalPassMs: 20_000,
    onSegment: (s) => segments.push(s), onError: () => {},
    transcribe: async () => {
      if (++calls === 1) throw Object.assign(new Error('stt unavailable'), { kind: 'unavailable' });
      return await speechToText() as never;
    },
  });
  for (const csrc of sources) pipeline.recordTransportEvent({ csrc, active: true, tMs: 0 });
  for (let i = 0; i < 8; i++) { now = i * 500; pipeline.feedMixedAudio(new Float32Array(8000).fill(0.1), now); }
  now = 4000;
  void pipeline.requestTranscription(sources[0], true);
  await new Promise((r) => setTimeout(r, 100));
  const stopping = Date.now();
  const disposed = pipeline.dispose().then(() => Date.now() - stopping);
  return { pipeline, segments, disposed, calls: () => calls };
}
{
  const { pipeline, segments, disposed } = await stopWhileWaiting(async () =>
    ({ text: 'the last words', language: 'en', duration: 4, segments: [{ text: 'the last words', start: 0, end: 3.9 }] }));
  const took = await disposed;
  check('at stop a request waiting for its retry is sent at once', took < 1000, `${took} ms`);
  check('… and its words are published', segments.some((s) => s.completed && s.text === 'the last words') && pipeline.missingRanges().length === 0, JSON.stringify(segments));
}
{
  // Speech-to-text answers nobody until long after the host has given up
  let answer!: (result: unknown) => void;
  const { pipeline, segments, calls } = await stopWhileWaiting(() => new Promise((r) => { answer = r; }), [201, 202]);
  await new Promise((r) => setTimeout(r, 25_000));
  pipeline.abandon('stop budget');
  const missing = pipeline.missingRanges();
  check('every source\'s last window is out when the budget runs out', calls() === 3, String(calls()));
  check('… and each is recorded as missing, once', missing.map((m) => `${m.speakerName} ${m.startMs}-${m.endMs} ${m.reason}`).sort().join()
    === 'CSRC 201 0-4000 stop budget,CSRC 202 0-4000 stop budget', JSON.stringify(missing));
  answer(Promise.reject(new Error('late')));
  await new Promise((r) => setTimeout(r, 1000));
  check('… a late failure adds nothing', pipeline.missingRanges().length === 2 && segments.every((s) => !s.completed), JSON.stringify(pipeline.missingRanges()));
}

// ── a long outage: the audio the waiting requests hold stays under its bound ──
{
  const outage = new SttOutagePolicy({ sttRetryBaseMs: 10_000, sttRetryMaxMs: 10_000, finalPassMs: 50, heldAudioMaxMs: 3000, onError: () => {} });
  const ended: { at: number; error: any }[] = [];
  const t0 = Date.now();
  const down = async (): Promise<never> => { throw Object.assign(new Error('stt unavailable'), { kind: 'unavailable' }); };
  // Five windows of one second each, sent one after another while speech-to-text is down.
  const runs = [0, 1, 2, 3, 4].map(() => outage.run(down, 16_000).catch((error) => { ended.push({ at: Date.now() - t0, error }); }));
  await new Promise((r) => setTimeout(r, 1000));
  check('with 5 s of windows waiting and a 3 s bound, the 2 oldest are given up at once',
    ended.length === 2 && ended.every((e) => e.at < 1000 && e.error?.kind === 'held-audio-bound'), JSON.stringify(ended.map((e) => [e.at, e.error?.kind])));
  outage.beginFinalPass();
  await Promise.all(runs);
  check('… the 3 within the bound wait for the final pass', ended.length === 5, String(ended.length));
  const given = ended.find((e) => e.error?.kind === 'held-audio-bound');
  outage.recordGivenUp('CSRC 1', 0, 1000, given?.error);
  check('… a window given up at the bound is recorded with that reason and the fault',
    /held-audio bound .*unavailable/.test(outage.missingRanges()[0]?.reason ?? ''), JSON.stringify(outage.missingRanges()));
}

// ── one lane's outage does not hold another lane's turn open ──
{
  let now = 0;
  const pipeline = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0, onsetGapMs: 1000,
    buffer: { scheduleSubmissions: false, now: () => now, silenceRmsThreshold: 0 },
    sttRetryBaseMs: 20, sttRetryMaxMs: 40, finalPassMs: 2000,
    onSegment: () => {}, onError: () => {},
    transcribe: async (_pcm, _prompt, context) => {
      if (context?.csrc === 301) return new Promise<never>(() => { /* never answers */ });
      return { text: 'words of the second lane', language: 'en', duration: 2, segments: [{ text: 'words of the second lane', start: 0, end: 1.9 } as never] };
    },
  });
  const feed = (from: number, to: number) => { for (now = from; now < to; now += 500) pipeline.feedMixedAudio(new Float32Array(8000).fill(0.1), now); };
  pipeline.recordTransportEvent({ csrc: 301, active: true, tMs: 0 });
  feed(0, 2000);
  void pipeline.requestTranscription(301, true);
  pipeline.recordTransportEvent({ csrc: 301, active: false, tMs: 2000 });
  pipeline.recordTransportEvent({ csrc: 302, active: true, tMs: 2000 });
  feed(2000, 4000);
  void pipeline.requestTranscription(302, true);
  await new Promise((r) => setTimeout(r, 100));
  feed(6000, 7000);   // the same source again after a pause: its first turn closes
  await new Promise((r) => setTimeout(r, 500));
  check('a closed turn is released while another lane waits on speech-to-text', pipeline.health().openSources === 2, String(pipeline.health().openSources));
}

// ── a window given up at the held bound leaves the window: it is not sent again, and later text does not cover it ──
{
  let now = 0;
  let down = true;
  const sent: number[] = [];
  const segments: TeamsCsrcTranscriptSegment[] = [];
  const pipeline = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0, onsetGapMs: 1000,
    buffer: { scheduleSubmissions: false, now: () => now, silenceRmsThreshold: 0 },
    sttRetryBaseMs: 20, sttRetryMaxMs: 40, finalPassMs: 2000, heldAudioMaxMs: 500,
    onSegment: (s) => segments.push(s), onError: () => {},
    transcribe: async (pcm) => {
      sent.push(pcm.length / 16);
      if (down) throw Object.assign(new Error('stt unavailable'), { kind: 'unavailable' });
      return { text: 'words after the outage', language: 'en', duration: 2, segments: [{ text: 'words after the outage', start: 0, end: 1.9 } as never] };
    },
  });
  const feed = (from: number, to: number) => { for (now = from; now < to; now += 500) pipeline.feedMixedAudio(new Float32Array(8000).fill(0.1), now); };
  pipeline.recordTransportEvent({ csrc: 401, active: true, tMs: 0 });
  feed(0, 2000);
  void pipeline.requestTranscription(401, true);
  await new Promise((r) => setTimeout(r, 200));
  down = false;
  feed(2000, 4000);
  void pipeline.requestTranscription(401, true);
  await new Promise((r) => setTimeout(r, 200));
  const missing = pipeline.missingRanges();
  check('the window given up at the bound is recorded once, over the audio it held',
    missing.length === 1 && missing[0].startMs === 0 && missing[0].endMs === 2000 && /held-audio bound/.test(missing[0].reason), JSON.stringify(missing));
  check('… and the next request carries only the audio after it', sent.at(-1) === 2000, JSON.stringify(sent));
  const rows = segments.filter((s) => s.text);
  check('… and no text is published over the gap', rows.length > 0 && rows.every((s) => s.startMs >= 2000), JSON.stringify(rows.map((s) => [s.startMs, s.endMs])));
}

if (failed) { console.error(`\n❌ teams-stt-outage: ${failed} check(s) failed`); process.exit(1); }
console.log('✅ teams-stt-outage: failed windows are kept and retried; the final pass is bounded');
