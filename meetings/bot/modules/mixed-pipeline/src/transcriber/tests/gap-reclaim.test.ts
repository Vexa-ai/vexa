/**
 * The segmenter calls some speech silence, and only audio inside a turn is ever transcribed. So the gap before a
 * turn is sent with it when it carries energy; real silence never is. The turn's own span, which naming reads,
 * does not change.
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

/** One run: audio 0..9s, a turn over 0..1s, a 5s GAP the segmenter calls silence, then a
 *  turn over 6..9s. `gapLoud` decides whether the gap carries energy. Returns the duration
 *  (seconds) of every window handed to STT, and the turn windows the namer saw. */
async function run(gapLoud: boolean): Promise<{ submitted: number[]; hints: number[] }> {
  const submitted: number[] = [];
  const hints: number[] = [];
  let emit!: (ev: BoundaryEvent) => void;
  const tc = await ChunkedTranscriber.create({
    language: 'en',
    transcribe: async (pcm: Float32Array): Promise<TranscriptionResult> => {
      submitted.push(pcm.length / SR);
      return { text: 'x', language: 'en', language_probability: 0.99, duration: pcm.length / SR,
        segments: [{ text: 'x', start: 0, end: pcm.length / SR, no_speech_prob: 0, avg_logprob: -0.1, compression_ratio: 1 } as any] } as any;
    },
    publish: () => {}, publishPending: () => {}, clearPending: () => {}, rename: () => {},
    onHintOutcome: () => {},
    makeSegmenter: (onBoundary) => { emit = onBoundary; return Promise.resolve<BoundarySource>({ appendFrame: async () => {}, reset() {} }); },
    log: (m) => { const g = /reclaim turn=\d+ (\d+(?:\.\d+)?)\.\.(\d+(?:\.\d+)?)/.exec(m); if (g) hints.push(Number(g[2]) - Number(g[1])); },
  });

  const feed = (fromSec: number, durSec: number, amp: number): void => {
    const a = new Float32Array(Math.round(SR * durSec)); a.fill(amp); tc.feedAudio(a, fromSec * 1000);
  };
  emit({ kind: 'silence→speaker', tMs: 0, confidence: 0.9 });
  feed(0, 1, 0.1);
  emit({ kind: 'speaker→silence', tMs: 1000, confidence: 0.9 });
  await sleep(200);
  // The stretch the segmenter got wrong (or right, when gapLoud=false).
  feed(1, 5, gapLoud ? 0.1 : 0.0);
  await sleep(200);
  feed(6, 3, 0.1);
  emit({ kind: 'silence→speaker', tMs: 6000, confidence: 0.9 });
  await sleep(200);
  emit({ kind: 'speaker→silence', tMs: 9000, confidence: 0.9 });
  await sleep(200);
  await tc.dispose();
  return { submitted, hints };
}

process.env.VEXA_TRACE_SPANS = '1';   // the reclaim trace is how the test reads the decision

const loud = await run(true);
const quiet = await run(false);

check('speech the segmenter missed IS submitted (a window covers the 5s gap)',
  loud.submitted.some((d) => d >= 5), JSON.stringify(loud.submitted));
check('the reclaim is bounded to the gap, not the whole ring',
  loud.hints.length > 0 && loud.hints.every((d) => d <= 10_000), JSON.stringify(loud.hints));
check('a SILENT gap is never reclaimed (Whisper is not fed silence)',
  quiet.hints.length === 0 && !quiet.submitted.some((d) => d >= 5), JSON.stringify({ hints: quiet.hints, submitted: quiet.submitted }));

if (failed) { console.error(`\n❌ gap-reclaim: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ gap-reclaim: a segmenter false negative no longer deletes speech, and silence is still never submitted.');
