/**
 * handover-name.smoke — one speaker stops and the next starts 200 ms later, on a platform whose
 * hints do not cut turns (Zoom, Teams). The STT window of the first turn runs on into the second
 * speaker's audio; the first speaker's words must never appear under the second one's name.
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const LAG = 250;   // a tile lights and goes dark this long after the voice

/** Final speaker name of every row of the first turn. */
async function firstTurnNames(aliceMs: number): Promise<string[]> {
  let emit!: (ev: BoundaryEvent) => void;
  const rows = new Map<string, string>();
  const tc = await ChunkedTranscriber.create({
    language: 'en',
    transcribe: async (pcm) => {
      const secs = pcm.length / 16000;
      return { text: 'hello world this is a test', language: 'en', language_probability: 0.99, duration: secs,
        segments: [{ text: 'hello world this is a test', start: 0, end: secs, no_speech_prob: 0.01, avg_logprob: -0.2, compression_ratio: 1.1 } as any] };
    },
    publish: (speaker, confirmed) => { for (const c of confirmed) rows.set(c.segmentId!, speaker); },
    publishPending: () => {}, clearPending: () => {},
    rename: (_from, to, segs) => { for (const s of segs) rows.set(s.segmentId!, to); },
    makeSegmenter: async (onBoundary): Promise<BoundarySource> => { emit = onBoundary; return { appendFrame: async () => {}, reset: () => {} }; },
    log: () => {},
  });
  const frame = new Float32Array(1600).fill(0.05);
  const feed = (from: number, to: number) => { for (let t = from; t < to; t += 100) tc.feedAudio(frame, t); };

  const stop = 1000 + aliceMs, bob = stop + 200;
  emit({ tMs: 1000, kind: 'silence→speaker', confidence: 0.9 });
  tc.recordHint('Alice', 'dom-active', 1000 + LAG);
  feed(1000, bob + 600);
  tc.recordHint('Alice', 'dom-active', stop + LAG, true);
  tc.recordHint('Bob', 'dom-active', bob + LAG);
  emit({ tMs: stop, kind: 'speaker→silence', confidence: 0.9 });   // the segmenter reports late
  emit({ tMs: bob, kind: 'silence→speaker', confidence: 0.9 });
  await sleep(100);
  feed(bob + 600, bob + 3000);
  emit({ tMs: bob + 3000, kind: 'speaker→silence', confidence: 0.9 });
  await sleep(100);
  await tc.dispose();
  return [...rows].filter(([id]) => id.startsWith('turn:0:')).map(([, name]) => name);
}

async function main() {
  const long = await firstTurnNames(1500);
  const short = await firstTurnNames(1000);
  console.log(`1.5 s turn: ${JSON.stringify(long)}   1.0 s turn: ${JSON.stringify(short)}`);
  const ok = long.length > 0 && long.every((n) => n === 'Alice')
    && short.length > 0 && short.every((n) => /^seg_\d+$/.test(n));
  console.log(ok
    ? '✅ PASS handover-name: the first speaker keeps a 1.5 s turn, and a 1.0 s turn stays unnamed'
    : '❌ FAIL handover-name: expected Alice on the 1.5 s turn and no name on the 1.0 s turn');
  process.exit(ok ? 0 : 1);
}
main().catch((e) => { console.error(e?.message || e); process.exit(1); });
