/**
 * A mix keeps its time: what is left out becomes silence, and the published rows stand where the words were said.
 * The lane, its turns and its sound store are the real ones; only the model's scores and the speech-to-text are stand-ins.
 * Takes about 20 s, since the lane works by the wall clock. Run: npx tsx src/wiring/tests/mix-clock.test.ts
 */
import { ChunkedTranscriber, PyannoteSegmenter } from '@vexa/mixed-pipeline';
import { createRemoteAudioActivityTap } from '../../orchestrator/aloneness/activity-tap.js';
import { createRefusalGate } from '../../refusal/gate.js';
import type { BackendCapture, MeetingBackend } from '../../sources/port.js';
import { createBotPipeline } from '../../transcription/index.js';
import { createBackendPipeline } from '../meeting-backend.js';
import { createMixClock, LONGEST_FILL_MS } from '../mix-clock.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

function clock() {
  const fed: Array<[number, number, boolean]> = [];
  const mix = createMixClock((pcm, tsMs) => { fed.push([tsMs, pcm.length / 16, pcm.some((s) => s !== 0)]); });
  return { fed, say: (tsMs: number, ms = 100) => mix(new Float32Array(ms * 16).fill(0.2), tsMs) };
}
{
  const c = clock();
  c.say(1000); c.say(1350);
  check('time left out is filled with silence up to the next frame',
    JSON.stringify(c.fed) === '[[1000,100,true],[1100,100,false],[1200,100,false],[1300,50,false],[1350,100,true]]', JSON.stringify(c.fed));
}
{
  const c = clock();
  for (let i = 0; i < 500; i++) c.say(1000 + i * 100 + (i % 2 ? 35 : 0));
  check('an unsteady clock adds no silence, however long it goes on', c.fed.length === 500, String(c.fed.length));
}
{
  const c = clock();
  c.say(1000); c.say(3_601_000);
  const silence = c.fed.filter(([, , voice]) => !voice).reduce((sum, [, ms]) => sum + ms, 0);
  check('an hour without sound is not an hour of silence to work through', silence === LONGEST_FILL_MS, String(silence));
}

const RATE = 16000, FRAMES = 589;
/** Stands in for the model's scores: a slice of the window is one person's voice or silence, by its loudness. */
const scores = async ({ window }: { window: Float32Array }) => {
  const data = new Float32Array(FRAMES * 7), step = window.length / FRAMES;
  for (let f = 0; f < FRAMES; f++) {
    const loud = window.subarray(Math.floor(f * step), Math.floor((f + 1) * step)).some((s) => Math.abs(s) > 0.01);
    data[f * 7 + (loud ? 1 : 0)] = 9;
  }
  return { logits: { dims: [1, FRAMES, 7], data } };
};
/** Stands in for the speech-to-text: words wherever half a second holds a voice, each round told by its loudness. */
const transcribe = async (pcm: Float32Array) => {
  const segments: Array<{ start: number; end: number; text: string }> = [];
  for (let i = 0; i < pcm.length; i += RATE / 2) {
    const part = pcm.subarray(i, i + RATE / 2);
    const peak = part.reduce((m, s) => Math.max(m, Math.abs(s)), 0);
    if (peak > 0.01) segments.push({ start: i / RATE, end: (i + part.length) / RATE, text: ` round${Math.round((peak - 0.1) * 100)}` });
  }
  return { text: segments.map((s) => s.text).join(''), language: 'en', language_probability: 1, duration: pcm.length / RATE, segments };
};

/** Eight times one second of Ada and one second of nothing; when each round was published to begin and end. */
async function rounds(pause: 'sent' | 'left out'): Promise<Map<string, [number, number]>> {
  const t0 = Date.now(), rows = new Map<string, [number, number]>();
  const engine = createBotPipeline({ platform: 'teams', meetingUrl: 'https://example.test/a', botName: 'Vexa', redisUrl: 'redis://none', transcribeEnabled: true } as never, {
    publish: async (row: { completed: boolean; text: string; start: number; end: number }) => {
      const [start, end] = [row.start - t0 / 1000, row.end - t0 / 1000];
      if (row.completed) for (const word of row.text.trim().split(' ')) {      // a round may come in several rows
        const known = rows.get(word) ?? [start, end];
        rows.set(word, [Math.min(known[0], start), Math.max(known[1], end)]);
      }
    },
  } as never, {
    sound: 'mix', transcribe: transcribe as never,
    createMixedTranscriber: (async (cb: object) => ChunkedTranscriber.create({
      ...cb, log: () => { /* */ },
      makeSegmenter: async (onBoundary: unknown) => Object.assign(new (PyannoteSegmenter as never as new (cfg: object) => object)({ inferIntervalMs: 500, onBoundary }),
        { model: scores, processor: async (window: Float32Array) => ({ window }) }),
    } as never)) as never,
  });
  let capture!: BackendCapture;
  const backend = { name: 'other', sound: 'mix', join: {} as MeetingBackend['join'], channelKey: String,
    startCapture: async (c: BackendCapture) => { capture = c; return async () => { /* */ }; } } as MeetingBackend;
  const pipeline = createBackendPipeline({ backend, engine, gate: createRefusalGate(), activity: createRemoteAudioActivityTap(), recordFault: () => { failed++; }, log: () => { /* */ } });
  await pipeline.start();
  for (let i = 0; i < 180; i++) {
    const at = t0 + i * 100, voice = i < 160 && i % 20 < 10, level = 0.1 + 0.01 * Math.floor(i / 20);
    if (voice && i % 10 === 0) capture.speaking('Ada', at);
    if (voice || pause === 'sent') capture.mix(Float32Array.from({ length: 1600 }, (_, k) => (voice ? level * Math.sin((k + i * 1600) / 8) : 0)), at);
    await new Promise((r) => setTimeout(r, Math.max(0, at + 100 - Date.now())));
  }
  await pipeline.stop();
  return rows;
}
const [sent, leftOut] = await Promise.all([rounds('sent'), rounds('left out')]);
for (const [how, rows] of [['sent', sent], ['left out', leftOut]] as const) {
  // The first two rounds are over before the lane has heard enough to cut turns. Half a second is the stand-in's step.
  for (let n = 2; n < 8; n++) {
    const row = rows.get(`round${n}`);
    check(`pauses ${how}: round ${n} is published where it was said`,
      !!row && Math.abs(row[0] - n * 2) <= 0.6 && Math.abs(row[1] - (n * 2 + 1)) <= 0.6, JSON.stringify(row));
  }
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nmix-clock: all passed');
process.exit(0);
