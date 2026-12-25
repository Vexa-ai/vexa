/**
 * A call that ends with nobody pressing (the speaker left, or a stop asked through the API) keeps its words when
 * speech-to-text is slow: the stop waits for the answers still owed while they are on their way. Only a termination
 * signal's budget cuts, and what it cuts is recorded as missing. A dead speech service, or one that never answers,
 * still lets the stop end.
 * Both lanes, per channel and mixed; the speech-to-text and the speaker model's scores are stand-ins.
 *   npx tsx src/transcription/tests/slow-answer-stop.test.ts
 */
import '../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, PyannoteSegmenter } from '@vexa/mixed-pipeline';
import { createBotPipeline } from '../bot-pipeline.js';
import type { Invocation } from '../../config/index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const quiet = console.log;
console.log = ((log) => (...a: unknown[]) => { if (/✅|❌/.test(String(a[0]))) log(...a); })(console.log);
console.warn = () => { /* the lanes' own lines */ };
console.error = () => { /* the lanes' own lines */ };

const SR = 16000, FRAME = 1600, WORDS = 'the words of the call';
/** Voiced syllables, four a second, on a gliding pitch. */
function speech(samples: number): Float32Array {
  let phase = 0;
  return new Float32Array(samples).map((_, n) => {
    const t = n / SR;
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return 0.1 * Math.max(0, Math.sin(2 * Math.PI * 4 * t)) * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  });
}

type Service = 'slow' | 'dead' | 'held';
/** The speech-to-text: `slow` answers every request after 60 s; `dead` refuses each at once; `held` never answers. */
const service = (kind: Service, counts: { requests: number }) => async (pcm: Float32Array) => {
  counts.requests++;
  if (kind === 'dead') throw Object.assign(new Error('stt unavailable (HTTP 503): down'), { source: 'stt', kind: 'unavailable', status: 503, retryable: true });
  if (kind === 'held') await new Promise(() => { /* never answered */ });
  await sleep(60_000);
  const duration = pcm.length / SR;
  return { text: WORDS, language: 'en', language_probability: 1, duration,
    segments: [{ start: 0, end: duration, text: WORDS, avg_logprob: -0.2, no_speech_prob: 0.01 }] };
};

/** The speaker model's scores: a slice of the window is one voice or silence, by its loudness. */
const FRAMES = 589;
const scores = async ({ window }: { window: Float32Array }) => {
  const data = new Float32Array(FRAMES * 7), step = window.length / FRAMES;
  for (let f = 0; f < FRAMES; f++) data[f * 7 + (window.subarray(Math.floor(f * step), Math.floor((f + 1) * step)).some((s) => Math.abs(s) > 0.01) ? 1 : 0)] = 9;
  return { logits: { dims: [1, FRAMES, 7], data } };
};

/** One person speaks 3 s and leaves 4 s later; the call is then stopped, with `budgetMs` when a signal stands. */
async function call(lane: 'per channel' | 'mixed', kind: Service, budgetMs?: number, signalAfterMs?: number) {
  const counts = { requests: 0 };
  const rows = new Map<string, string>();
  const inv = { platform: lane === 'mixed' ? 'jitsi' : 'google_meet', meetingUrl: 'https://meet.example.test/a', botName: 'Vexa',
    redisUrl: 'redis://none', transcribeEnabled: true, transcriptionServiceUrl: 'http://stt.example.test' } as Invocation;
  const engine = createBotPipeline(inv, {
    async publish(s) { if (s.completed !== false && s.text.trim()) rows.set(s.segment_id, s.text); else rows.delete(s.segment_id); },
    async retract(ids) { for (const id of ids) rows.delete(id); },
  }, {
    transcribe: service(kind, counts) as never,
    ...(lane === 'mixed' ? {
      sound: 'mix' as const,
      createMixedTranscriber: (async (cb: object) => ChunkedTranscriber.create({
        ...cb, log: () => { /* */ },
        makeSegmenter: async (onBoundary: unknown) => Object.assign(new (PyannoteSegmenter as never as new (cfg: object) => object)({ inferIntervalMs: 500, onBoundary }),
          { model: scores, processor: async (window: Float32Array) => ({ window }) }),
      } as never)) as never,
    } : {}),
  });
  await engine.start();
  const voice = speech(3 * SR);
  const t0 = Date.now();
  for (let i = 0; i < voice.length; i += FRAME) {
    const at = t0 + (i / SR) * 1000;
    if (lane === 'mixed') {
      if (i === 0) engine.recordHint('Ada', at);
      engine.feedMixedAudio(voice.slice(i, i + FRAME), at);
    } else engine.feedAudio(0, 'Ada', voice.slice(i, i + FRAME), at);
    await sleep(Math.max(0, at + 100 - Date.now()));
  }
  if (lane === 'mixed') engine.recordHint('Ada', Date.now(), true);
  await sleep(4_000);                                     // the speaker left; the room is empty
  const stopAt = Date.now();
  // A termination signal that comes while the stop already waits gives the same stop its budget.
  if (signalAfterMs !== undefined) setTimeout(() => { void engine.stop(budgetMs); }, signalAfterMs);
  await engine.stop(signalAfterMs === undefined ? budgetMs : undefined);
  return { words: [...rows.values()].join(' '), took: Date.now() - stopAt, missing: engine.missingRanges?.() ?? [], requests: counts.requests };
}

async function main(): Promise<void> {
  setTimeout(() => { quiet('❌ a stop never ended'); process.exit(1); }, 30 * 60_000);
  for (const lane of ['per channel', 'mixed'] as const) {
    const slow = await call(lane, 'slow');
    check(`${lane}: a call that ended by itself keeps every word a slow service gives after 60 s`,
      slow.words.includes(WORDS) && slow.missing.length === 0, JSON.stringify(slow));

    const signalled = await call(lane, 'slow', 15_000);
    check(`${lane}: under a termination signal the stop ends inside its budget, and what it cut is recorded as missing`,
      signalled.took <= 15_500 && signalled.missing.length > 0, JSON.stringify(signalled));

    const late = await call(lane, 'slow', 10_000, 5_000);
    check(`${lane}: a signal that comes while the stop waits cuts it to its budget, and what it cut is recorded as missing`,
      late.took <= 15_500 && late.missing.length > 0, JSON.stringify(late));

    const dead = await call(lane, 'dead');
    check(`${lane}: a dead service still lets the stop end, and the audio is recorded as missing`,
      dead.took <= 60_000 && dead.missing.length > 0 && dead.requests > 0, JSON.stringify(dead));

    const held = await call(lane, 'held');
    check(`${lane}: a service that never answers still lets the stop end, and the audio is recorded as missing`,
      held.took <= 120_000 && held.missing.length > 0 && held.requests > 0, JSON.stringify(held));
  }
  if (failed) { quiet(`\n❌ slow-answer stop: ${failed} check(s) failed`); process.exit(1); }
  quiet('\n✅ slow-answer stop: words owed are waited for unless a signal cuts');
  process.exit(0);
}

void main();
