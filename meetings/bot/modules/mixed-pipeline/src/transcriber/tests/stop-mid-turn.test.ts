/**
 * A meeting that stops while somebody speaks: the open turn ends where the audio does, so its last words are sent
 * and published, or recorded as missing when speech-to-text gives them no text. The audio carries its own words: each
 * second has a level of its own, and the stand-in for speech-to-text answers one word for each level it is sent.
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';
import type { TranscriptionResult } from '@vexa/transcribe-whisper';

const SR = 16000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const LEVEL = 0.1, STEP = 0.01;
/** Voiced syllables, four a second, on a gliding pitch with overtones: a voice to the lane. */
let phase = 0;
const voice = (n: number): number => {
  const t = n / SR, syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
  phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
  return 0.2 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
};
const wordsOf = (pcm: Float32Array): { text: string; start: number; end: number }[] => {
  const out: { text: string; start: number; end: number }[] = [];
  for (let at = 0; at < pcm.length; at++) {
    const text = `word${Math.round((Math.abs(pcm[at]) - LEVEL) / STEP)}`;
    if (out.at(-1)?.text === text) out.at(-1)!.end = (at + 1) / SR;
    else out.push({ text, start: at / SR, end: (at + 1) / SR });
  }
  return out;
};

async function lane(answer: (pcm: Float32Array, call: number) => { text: string; start: number; end: number }[]) {
  const confirmed: string[] = [];
  let emit!: (ev: BoundaryEvent) => void, calls = 0, second = 0;
  const tc = await ChunkedTranscriber.create({
    language: 'en',
    transcribe: async (pcm) => {
      const segments = answer(pcm, ++calls).map((s) => ({ ...s, no_speech_prob: 0, avg_logprob: -0.1, compression_ratio: 1 }));
      return { text: segments.map((s) => s.text).join(' '), language: 'en', language_probability: 0.99, segments } as unknown as TranscriptionResult;
    },
    publish: (_name, segments) => { for (const s of segments) confirmed.push(s.text); },
    publishPending: () => {}, clearPending: () => {}, rename: () => {},
    makeSegmenter: (onBoundary) => { emit = onBoundary; return Promise.resolve<BoundarySource>({ appendFrame: async () => {}, reset() {} }); },
    log: () => {},
  });
  return {
    tc, confirmed,
    opens: () => emit({ kind: 'silence→speaker', tMs: 0, confidence: 0.9 }),
    feed: (seconds: number, signal?: (n: number) => number) => {
      for (let k = 0; k < seconds; k++, second++) {
        const said = (n: number) => (n % 80 < 40 ? 1 : -1) * (LEVEL + second * STEP);
        tc.feedAudio(Float32Array.from({ length: SR }, (_, n) => (signal ? signal(second * SR + n) : said(n))), second * 1000);
      }
    },
    calls: () => calls,
  };
}
const said = (n: number) => Array.from({ length: n }, (_, k) => `word${k}`);

// ── the meeting stops between two passes ───────────────────────────────────
{
  const l = await lane(wordsOf);
  l.opens(); l.feed(3); await sleep(1200);
  check('the open turn was sent once', l.calls() >= 1, `${l.calls()} calls`);
  l.feed(4);
  await l.tc.dispose();
  check('every word of the open turn is published, the last ones too', JSON.stringify(l.confirmed) === JSON.stringify(said(7)), JSON.stringify(l.confirmed));
  check('nothing is recorded as missing', l.tc.missingRanges().length === 0, JSON.stringify(l.tc.missingRanges()));
}
// ── the meeting stops before the turn was ever sent ────────────────────────
{
  const l = await lane(wordsOf);
  l.opens(); l.feed(2);
  await l.tc.dispose();
  check('a turn that was never sent is sent at the stop', JSON.stringify(l.confirmed) === JSON.stringify(said(2)), JSON.stringify(l.confirmed));
}
// ── the last window gets no text ───────────────────────────────────────────
{
  const l = await lane((_pcm, call) => (call === 1 ? [{ text: 'the first words', start: 0, end: 3 }] : []));
  l.opens(); l.feed(3, voice); await sleep(1200);
  l.feed(4, voice);
  await l.tc.dispose();
  const [m] = l.tc.missingRanges();
  check('the draft stands for what it heard', JSON.stringify(l.confirmed) === JSON.stringify(['the first words']), JSON.stringify(l.confirmed));
  check('the voice after the draft is recorded as missing', !!m && Math.abs(m.startMs - 3000) < 300 && Math.abs(m.endMs - 7000) < 300,
    JSON.stringify(l.tc.missingRanges()));
}
// ── the last window is too quiet to be sent ────────────────────────────────
{
  const l = await lane((_pcm, call) => (call === 1 ? [{ text: 'the first words', start: 0, end: 3 }] : []));
  l.opens(); l.feed(3, (n) => voice(n) * 0.12); await sleep(1200);
  l.feed(9, (n) => voice(n) * 0.06);
  await l.tc.dispose();
  const [m] = l.tc.missingRanges();
  check('a quiet last window is not sent', l.calls() === 1, `${l.calls()} calls`);
  check('its voice after the draft is recorded as missing', !!m && m.reason === 'voice heard, too quiet to send'
    && Math.abs(m.startMs - 3000) < 300 && Math.abs(m.endMs - 12_000) < 300, JSON.stringify(l.tc.missingRanges()));
}

if (failed) { console.error(`\n❌ stop-mid-turn: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ stop-mid-turn: a stop in the middle of a turn loses no word without a trace.');
