/**
 * Silence is not captured: what is said after a pause lies later in the meeting than its place in the window says.
 * Every row gets the time its words were spoken at, and no word is published twice. The audio carries its own words:
 * each second has a level of its own, and the stand-in for speech-to-text answers one word for each level it is sent.
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';
import { CutClock } from '../audio-ring.js';
import type { TranscriptionResult } from '@vexa/transcribe-whisper';

const SR = 16000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
const LEVEL = 0.1, STEP = 0.01;
type Segment = { text: string; start: number; end: number };
const wordsOf = (pcm: Float32Array): Segment[] => {
  const out: Segment[] = [];
  for (let at = 0; at < pcm.length; at++) {
    const text = `word${Math.round((Math.abs(pcm[at]) - LEVEL) / STEP)}`;
    if (out.at(-1)?.text === text) out.at(-1)!.end = (at + 1) / SR;
    else out.push({ text, start: at / SR, end: (at + 1) / SR });
  }
  return out;
};

async function lane(refused: (call: number) => boolean = () => false) {
  const rows: { text: string; startMs: number; endMs: number }[] = [];
  let emit!: (ev: BoundaryEvent) => void, calls = 0, word = 0;
  const tc = await ChunkedTranscriber.create({
    language: 'en', sttRetryBaseMs: 3000,
    transcribe: async (pcm) => {
      if (refused(++calls)) throw Object.assign(new Error('refused'), { kind: 'server', status: 503 });
      const segments = wordsOf(pcm).map((s) => ({
        ...s, words: [{ word: s.text, start: s.start, end: s.end, probability: 1 }], no_speech_prob: 0, avg_logprob: -0.1, compression_ratio: 1,
      }));
      return { text: segments.map((s) => s.text).join(' '), language: 'en', language_probability: 0.99, segments } as unknown as TranscriptionResult;
    },
    publish: (_name, segments) => { for (const { text, startMs, endMs } of segments) rows.push({ text, startMs, endMs }); },
    publishPending: () => {}, clearPending: () => {}, rename: () => {},
    makeSegmenter: (onBoundary) => { emit = onBoundary; return Promise.resolve<BoundarySource>({ appendFrame: async () => {}, reset() {} }); },
    log: () => {},
  });
  return {
    tc, rows, calls: () => calls,
    opens: () => emit({ kind: 'silence→speaker', tMs: 0, confidence: 0.9 }),
    closes: (tMs: number) => emit({ kind: 'speaker→silence', tMs, confidence: 0.9 }),
    /** One word, said for a second from `atSec`. */
    say: (atSec: number) => {
      const level = LEVEL + word++ * STEP;
      tc.feedAudio(Float32Array.from({ length: SR }, (_, n) => (n % 80 < 40 ? 1 : -1) * level), atSec * 1000);
    },
  };
}
const times = (rows: { text: string; startMs: number; endMs: number }[]) =>
  rows.map((r) => `${r.text} ${Math.round(r.startMs / 100) / 10}-${Math.round(r.endMs / 100) / 10}`).join(', ');
const spoken = (at: number[]) => at.map((sec, i) => `word${i} ${sec}-${sec + 1}`).join(', ');

// ── pauses inside a turn that is confirmed while it goes on ──────────────────
{
  const at = [0, 1, 2, 5, 6, 7, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20];
  const l = await lane();
  l.opens();
  for (const sec of at) { l.say(sec); await sleep(1200); }
  check('words were confirmed while the turn was open', l.rows.length >= 4, `${l.rows.length} rows`);
  await l.tc.dispose();
  check('every word is published once, at the time it was said', times(l.rows) === spoken(at), times(l.rows));
}

// ── the closing window is refused and sent again after the pause has left the ring ──
{
  const at = [0, 1, 7, 8];
  const l = await lane((call) => call <= 2);
  l.opens();
  for (const sec of at) l.say(sec);
  await sleep(600);
  l.closes(9000);
  await sleep(400);
  for (let sec = 20; sec < 170; sec++) l.tc.feedAudio(new Float32Array(SR), sec * 1000);
  await sleep(20_000);
  await l.tc.dispose();
  const kept = l.rows.filter((r) => r.startMs < 20_000);
  check('a window sent again keeps the times of its words', times(kept) === spoken(at), `${times(kept)} | ${JSON.stringify(l.tc.missingRanges())} after ${l.calls()} calls`);
}

// ── the clock of one cut ───────────────────────────────────────────────────
{
  const clock = new CutClock(1000, [{ tMs: 1000, ms: 2000 }, { tMs: 8000, ms: 1000 }]);
  check('a stretch that ends at a pause ends before it', clock.endAt(2000) === 3000 && clock.endAt(2040) === 3040);
  check('a stretch that starts at a pause starts after it', clock.startAt(2000) === 8000);
  check('sound after a pause lies later', clock.startAt(2500) === 8500 && clock.endAt(3000) === 9000);
  check('a time finds its place, and one in the pause the place of the pause',
    clock.placeOf(2500) === 1500 && clock.placeOf(5000) === 2000 && clock.placeOf(8400) === 2400);
  const word = clock.inAudioTime({ start: 1.95, end: 2.05 });
  check('a word across the edge of a pause keeps its length', word.end - word.start >= 0.099, JSON.stringify(word));
  const late = new CutClock(1000, [{ tMs: 4000, ms: 1000 }]);
  check('a cut that begins in a pause starts with its first sound', late.startAt(0) === 4000 && late.endAt(40) === 4040 && late.placeOf(1000) === 0);
  const span = { start: 0.1, end: 0.7 };
  check('a cut without a pause keeps every number', new CutClock(0, [{ tMs: 0, ms: 256 }, { tMs: 270, ms: 730 }]).inAudioTime(span) === span);
}

if (failed) { console.error(`\n❌ silence-not-captured: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('✅ silence-not-captured: words after a pause are published once, at their own time.');
process.exit(0);
