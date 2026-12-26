/**
 * The segmenter with a slow model: at most one run is in flight, and a run reads as heard only the audio it was
 * given, so the padding of a window that is not full yet is never taken for a speaker going quiet.
 *
 * The model is a stub that labels each frame by the audio it was given: speaker 1 where the window holds sound,
 * silence where it holds padding.
 *
 * Run: npx tsx src/turns/tests/pyannote-runs.test.ts
 */
import { PyannoteSegmenter } from '../pyannote-segmenter.js';
import type { BoundaryEvent } from '../turn-source.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};

const FRAMES = 589;
const WIDTH = 7;
const MODEL_MS = 300;   // slower than the 100 ms of audio that comes between two frames
let running = 0;
let mostAtOnce = 0;
let runs = 0;
const boundaries: BoundaryEvent[] = [];

const segmenter = new (PyannoteSegmenter as any)({ inferIntervalMs: 100, freshWindowMs: 1000, onBoundary: (e: BoundaryEvent) => boundaries.push(e) });
segmenter.processor = async (audio: Float32Array) => ({ audio });
segmenter.model = async ({ audio }: { audio: Float32Array }) => {
  runs++;
  mostAtOnce = Math.max(mostAtOnce, ++running);
  await new Promise((r) => setTimeout(r, MODEL_MS));
  running--;
  const data = new Float32Array(FRAMES * WIDTH);
  const per = audio.length / FRAMES;
  for (let f = 0; f < FRAMES; f++) {
    let loud = false;
    for (let i = Math.floor(f * per); i < Math.floor((f + 1) * per); i++) if (audio[i] !== 0) { loud = true; break; }
    data[f * WIDTH + (loud ? 1 : 0)] = 10;
  }
  return { logits: { dims: [1, FRAMES, WIDTH], data } };
};

// Four seconds of one voice, fed in 100 ms frames as capture does: not awaited, 100 ms apart.
const pending: Promise<unknown>[] = [];
for (let t = 0; t < 4000; t += 100) {
  pending.push(segmenter.appendFrame(new Float32Array(1600).fill(0.2), t));
  await new Promise((r) => setTimeout(r, 100));
}
await Promise.all(pending);

check('a slow model has at most one run in flight', mostAtOnce === 1, `at most ${mostAtOnce} at once over ${runs} runs`);
check('… and still runs while audio comes', runs >= 3, String(runs));
const cuts = boundaries.filter((b) => b.kind === 'speaker→silence');
check('one voice that never stops gives no speaker→silence cut in the first ten seconds', cuts.length === 0, JSON.stringify(boundaries));

if (failed) { console.error(`\n❌ pyannote-runs: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ pyannote-runs: one run at a time, and only the audio a run was given counts as heard');
process.exit(0);
