/**
 * Run the real lane over a clean recording and nothing else: no tape, no hints, no capture.
 *
 *   tsx src/replay/clean-audio-replay.ts --wav clean.wav --language ru \
 *     --stt-url http://localhost:8085 --out out.txt [--realtime] [--frame-ms 20] [--segmenter oneshot]
 *     [--stt-model <name>] [--out-json <json>] [--out-boundaries <json>] [--verbose]
 *
 * The tape replay measures naming on captured audio that capture may already have damaged. This
 * measures transcription on audio known to be intact, so a quality change belongs to the lane.
 *
 * `--segmenter oneshot` replaces the model with one always-open turn, which separates the confirm
 * loop from the cuts. VEXA_STT_TOKEN carries the bearer token. Without --stt-url the lane runs
 * against a stub.
 */
import { writeFileSync } from 'node:fs';
import { ChunkedTranscriber, PyannoteSegmenter, type BoundaryEvent } from '../index.js';
import { flag, option } from './command-line.js';
import { DurableRows } from './durable-rows.js';
import { sttFor } from './stt.js';
import { readWav16kMono } from './tape-files.js';

/** Any fixed epoch: only the distances matter. */
const T0 = 1_700_000_000_000;
const msOf = (samples: number): number => (samples / 16_000) * 1000;

async function main(): Promise<void> {
  const wav = option('wav');
  if (!wav) {
    console.error('usage: tsx src/replay/clean-audio-replay.ts --wav <16k mono wav> [--language ru] [--stt-url URL] [--out txt]');
    process.exit(2);
  }
  const pcm = readWav16kMono(wav);
  const frameMs = Number(option('frame-ms') ?? 20);
  const language = option('language') ?? 'en';
  const segmenter = option('segmenter') ?? 'pyannote';
  const durationMs = msOf(pcm.length);
  console.log(`wav: ${(durationMs / 1000).toFixed(1)}s, ${frameMs}ms frames, language=${language}, segmenter=${segmenter}`);

  const rows = new DurableRows();
  const stt = sttFor({ url: option('stt-url'), model: option('stt-model'), language }, (_pcm, second) => `w${second}`);
  const boundaries: BoundaryEvent[] = [];
  let cut: (ev: BoundaryEvent) => void = () => undefined;
  const lane = await ChunkedTranscriber.create({
    ...rows.sink(),
    language,
    transcribe: stt.transcribe,
    makeSegmenter: async (onBoundary) => {
      if (segmenter === 'oneshot') {
        cut = onBoundary;
        return { appendFrame: async () => {}, reset: () => {} };
      }
      return PyannoteSegmenter.create({ inferIntervalMs: 500, onBoundary: (ev) => { boundaries.push(ev); onBoundary(ev); } });
    },
    log: (m) => { if (flag('verbose')) console.log(m); },
  });

  cut({ tMs: T0, kind: 'silence→speaker', confidence: 0.9 });
  await feed(lane, pcm, Math.round((frameMs / 1000) * 16_000));
  cut({ tMs: T0 + durationMs, kind: 'speaker→silence', confidence: 0.9 });
  await lane.dispose();

  const ordered = rows.byTime();
  const text = ordered.map((row) => row.text).join(' ');
  const { calls, failures, audioMs } = stt.used;
  console.log(`\nrows: ${ordered.length} · retracted drafts: ${rows.retracted} · words: ${text.split(/\s+/).filter(Boolean).length}`);
  console.log(`STT: ${calls} call(s), ${failures} failure(s), ${(audioMs / 1000).toFixed(1)}s of audio submitted `
    + `(${(audioMs / durationMs).toFixed(2)}× the source duration)`);
  console.log(`turn stats: ${JSON.stringify(lane.stats())}`);

  const [out, outBoundaries, outJson] = [option('out'), option('out-boundaries'), option('out-json')];
  if (out) { writeFileSync(out, text + '\n'); console.log(`wrote transcript → ${out}`); }
  if (outBoundaries) {
    writeFileSync(outBoundaries, JSON.stringify(boundaries.map((b) => ({ s: (b.tMs - T0) / 1000, kind: b.kind }))) + '\n');
    console.log(`wrote ${boundaries.length} boundaries → ${outBoundaries}`);
  }
  if (outJson) { writeFileSync(outJson, JSON.stringify(ordered, null, 2) + '\n'); console.log(`wrote rows → ${outJson}`); }
}

/** Feed the recording frame by frame; with --realtime, at the pace it was spoken. */
async function feed(lane: ChunkedTranscriber, pcm: Float32Array, frameLength: number): Promise<void> {
  const startedAt = Date.now();
  for (let at = 0, i = 0; at < pcm.length; at += frameLength, i++) {
    const wait = startedAt + msOf(at) - Date.now();
    if (flag('realtime') && wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    lane.feedAudio(pcm.subarray(at, at + frameLength), T0 + msOf(at));
    if (!flag('realtime') && i % 50 === 0) await new Promise((resolve) => setImmediate(resolve));
  }
}

void main().catch((e) => { console.error('clean-audio-replay failed:', e); process.exit(1); });
