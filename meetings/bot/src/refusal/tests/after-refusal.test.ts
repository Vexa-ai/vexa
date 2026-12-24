/** What ends beside the frames when the gate closes. Run: npx tsx src/refusal/tests/after-refusal.test.ts */
import { createBotRecordingSink } from '../../recording/chunk-sink.js';
import { createGmeetBotPipeline } from '../../transcription/lanes/per-channel.js';
import type { Invocation } from '../../config/index.js';
import type { Transcribe } from '../../transcription/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { recordingUntilRefused, transcribeUntilRefused } from '../after-refusal.js';
import { createRefusalGate } from '../gate.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++;
};
const answer = (text: string): Awaited<ReturnType<Transcribe>> => ({ text, language: 'en', duration: 1, segments: [] });

{
  const gate = createRefusalGate();
  let calls = 0, release = (): void => {};
  const pressure = { backingOff: () => false };
  const slow = Object.assign(async () => { calls++; await new Promise<void>((r) => { release = r; }); return answer('secret'); }, { sttPressure: pressure });
  const guarded = transcribeUntilRefused(slow as Transcribe, gate);
  check('properties the lane reads are kept', (guarded as unknown as { sttPressure: unknown }).sttPressure === pressure);
  const first = guarded(new Float32Array(16));
  release();
  check('open: the answer passes', (await first).text === 'secret');
  const underway = guarded(new Float32Array(16));
  gate.closeAll('participant_refused');
  release();
  check('an answer on its way when the gate closes is thrown away', (await underway).text === '');
  check('after closing nothing is sent', (await guarded(new Float32Array(16))).text === '' && calls === 2, `calls ${calls}`);
}
{
  // The real lane: speech it still holds must not be sent by the final pass at the stop.
  const gate = createRefusalGate();
  const sent: number[] = [], published: string[] = [];
  const transcribe = transcribeUntilRefused(async (pcm) => { sent.push(pcm.length); return answer('held words'); }, gate);
  const sink = { publish: async (s: { text: string }) => { published.push(s.text); } } as unknown as TranscriptSink;
  const lane = createGmeetBotPipeline(transcribe, sink);
  await lane.start();
  const speech = Float32Array.from({ length: 1600 }, (_, i) => 0.3 * Math.sin(i / 5));
  for (let i = 0; i < 12; i++) lane.feedAudio(0, 'Ada', speech, 1_700_000_000_000 + i * 100);
  const before = sent.length;
  gate.closeAll('participant_refused');
  await lane.stop();
  check('the lane held speech when the gate closed', before === 0, `sent ${before}`);
  check('the final pass sends and publishes none of it', sent.length === 0 && published.length === 0, JSON.stringify({ sent, published }));
}
{
  const uploads: [number, boolean, number][] = [];
  const gate = createRefusalGate();
  const recording = recordingUntilRefused(createBotRecordingSink({
    inv: {} as Invocation, uploadChunk: async (seq, isFinal, _format, bytes) => { uploads.push([seq, isFinal, bytes.length]); },
  }), gate);
  recording.chunk('k', 0, false, 'webm', new Uint8Array(4));
  gate.closeAll('participant_refused');
  recording.chunk('k', 1, true, 'webm', new Uint8Array(8));
  recording.close('k');
  await new Promise((r) => setTimeout(r, 20));
  check('the chunk under way is dropped whole, and the recording is still marked complete',
    JSON.stringify(uploads) === '[[0,false,4],[1,true,0]]', JSON.stringify(uploads));
}
{
  const gate = createRefusalGate();
  const uploads: number[] = [];
  const recording = recordingUntilRefused(createBotRecordingSink({
    inv: {} as Invocation, uploadChunk: async (seq) => { uploads.push(seq); },
  }), gate);
  gate.closeAll('participant_refused');
  recording.chunk('k', 0, true, 'webm', new Uint8Array(8));
  recording.close('k');
  await new Promise((r) => setTimeout(r, 20));
  check('refused before the first chunk: nothing is stored and it is no fault', uploads.length === 0 && recording.report() === undefined);
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nafter a refusal: all passed');
