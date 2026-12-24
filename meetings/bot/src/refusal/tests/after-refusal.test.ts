/** What ends beside the frames when the gate closes. Run: npx tsx src/refusal/tests/after-refusal.test.ts */
import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { TranscriptionClient } from '@vexa/transcribe-whisper';
import { createBotRecordingSink } from '../../recording/chunk-sink.js';
import { createGmeetBotPipeline } from '../../transcription/lanes/per-channel.js';
import type { Invocation } from '../../config/index.js';
import type { Transcribe } from '../../transcription/index.js';
import type { TranscriptSink } from '../../orchestrator/ports.js';
import { feedUntilRefused, recordingUntilRefused, transcribeUntilRefused } from '../after-refusal.js';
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
  check('a call under way when the gate closes ends at once, with nothing', (await underway).text === '');
  release();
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
  // One of two people is left out in the middle of a sentence; the other goes on.
  const gate = createRefusalGate();
  const sent: string[] = [], shown = new Map<string, string>(), published: string[] = [];
  /** Tells whose sound was sent by how loud it is. */
  const whose = (pcm: Float32Array) => (pcm.some((v) => Math.abs(v) > 0.4) ? 'ada' : 'lin');
  let waiting: (() => void)[] = [];
  let slow = true;
  const transcribe = transcribeUntilRefused(async (pcm, _prompt, hint) => {
    if (slow) await new Promise<void>((r) => waiting.push(r));
    if (hint?.wanted?.() === false) return answer('');
    sent.push(whose(pcm));
    return { ...answer(`${whose(pcm)} words`), segments: [{ start: 0, end: pcm.length / 16000, text: `${whose(pcm)} words` }] } as never;
  }, gate);
  const sink = {
    publish: async (s: { segment_id: string; text: string; completed?: boolean }) => { published.push(s.text); shown.set(s.segment_id, s.text); },
    retract: async (s: { segment_id: string }) => { shown.delete(s.segment_id); },
  } as unknown as TranscriptSink;
  const lane = createGmeetBotPipeline(transcribe, sink);
  feedUntilRefused(gate, lane);
  await lane.start();
  let t = Date.now();
  const say = (key: string, seconds: number) => {
    const [channel, loud] = key === 'ada' ? [0, 0.6] : [1, 0.2];
    for (let i = 0; i < seconds * 10; i++) {
      gate.offer({ channel, name: key, key, nameSource: 'platform', tsMs: t + i * 100,
        pcm: Float32Array.from({ length: 1600 }, (_, n) => loud * Math.sin(n / 5)) } as never);
    }
  };
  const settle = (ms: number) => new Promise((r) => setTimeout(r, ms));
  say('ada', 8); say('lin', 8);
  await settle(2500);
  check('both have a request under way', waiting.length >= 2, String(waiting.length));
  gate.leaveOut('ada');
  slow = false;
  for (const go of waiting.splice(0)) go();
  t += 8000;
  say('ada', 4); say('lin', 4);
  await settle(2500);
  check('nothing of the person left out is sent or published', !sent.includes('ada') && !published.some((x) => x.includes('ada')), JSON.stringify({ sent, published }));
  gate.letBackIn('ada');
  t += 4000;
  say('ada', 6);
  await settle(2500);
  await lane.stop();
  check('the other person is transcribed all along', sent.includes('lin') && published.some((x) => x.includes('lin')), JSON.stringify({ sent, published }));
  check('back in, they are transcribed again', sent.includes('ada') && published.some((x) => x.includes('ada')), JSON.stringify({ sent, published }));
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
{
  // The real client against a real server: what waits for its turn or for a retry must not leave after the refusal.
  const gate = createRefusalGate();
  let requests = 0;
  const held: ServerResponse[] = [];
  const server = createServer((req, res) => { requests++; req.resume(); held.push(res); });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  const { port } = server.address() as AddressInfo;
  const client = new TranscriptionClient({
    serviceUrl: `http://127.0.0.1:${port}`, maxConcurrent: 1, retryDelayMs: 30, maySend: () => gate.state !== 'closed',
  });
  const audio = new Float32Array(1600).fill(0.1);
  const retried = client.transcribe(audio), queued = client.transcribe(audio);
  while (!held.length) await new Promise((r) => setTimeout(r, 5));
  gate.closeAll('participant_refused');
  held[0]!.writeHead(500).end();
  const answers = await Promise.all([retried, queued]);
  await new Promise((r) => setTimeout(r, 60));
  check('neither the retry nor the queued request leaves after the refusal', requests === 1, `requests ${requests}`);
  check('both answer with no speech', answers.every((a) => a.text === ''));
  server.close();
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log('\nafter a refusal: all passed');
