/**
 * A speech-to-text service with few slots, which refuses every request beyond them.
 *
 * A local HTTP server stands in for it: a request that finds a slot is answered after some seconds, any other gets
 * 503 with Retry-After: 1. The audio is a row of numbers, each a run of one amplitude, which the server reads back.
 */
import '../../../../../scripts/test-clock.mjs';
import { createServer } from 'node:http';
import { createGmeetPipeline, type TranscriptSegment, type TranscriptSink } from '../../index.js';
import { setLogger } from '../../log.js';
import { TranscriptionClient, setLogger as setClientLogger, type TranscriptionResult } from '@vexa/transcribe-whisper';

/** The bot's STOP_TRANSCRIBE_BUDGET_MS. */
const STOP_BUDGET_MS = 25_000;
const verbose = !!process.env.DBG;
setLogger(() => {});
setClientLogger(() => {});

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const SR = 16_000, FRAME = 1600;
/** Each number lasts half a second; the quietest is louder than room noise. */
const NUMBER_SEC = 0.5, FIRST = 30;
const decode = (pcm: Float32Array): TranscriptionResult => {
  const heard: { k: number; start: number; end: number }[] = [];
  for (let i = 0; i < pcm.length;) {
    const v = Math.round(pcm[i] * 1000), s = i;
    while (i < pcm.length && Math.round(pcm[i] * 1000) === v) i++;
    if (v >= FIRST) heard.push({ k: v - FIRST, start: s / SR, end: i / SR });
  }
  const segments = heard.map((h) => ({ start: h.start, end: h.end, text: `alpha${h.k} bravo${h.k * 7} charlie${h.k * 13}` }));
  return { text: segments.map((s) => s.text).join(' '), language: 'en', language_probability: 0.99, duration: pcm.length / SR, segments };
};
const numbersIn = (text: string) => (text.match(/alpha(\d+)/g) ?? []).map((w) => Number(w.slice(5)));
function wavFrom(body: Buffer): Float32Array {
  const at = body.indexOf('RIFF');
  const out = new Float32Array(body.readUInt32LE(at + 40) / 2);
  for (let i = 0; i < out.length; i++) out[i] = body.readInt16LE(at + 44 + i * 2) / 0x7fff;
  return out;
}

interface Say { sentences: number; numbers: number; pauseSec: number }

/** Speak in real time, then stop as the bot does: `abandon` when the stop budget is spent. */
async function note(service: { slots: (sinceStartMs: number) => number; answerMs: (n: number) => number }, say: Say, pipelineDrafts = false) {
  const started = Date.now();
  if (verbose) { const out = (m: unknown) => console.log(((Date.now() - started) / 1000).toFixed(1), m); setLogger(out); setClientLogger(out); }
  let busy = 0;
  const served: number[][] = [];
  const refusedAt: number[] = [];
  const server = createServer((req, res) => {
    const parts: Buffer[] = [];
    req.on('data', (c: Buffer) => parts.push(c));
    req.on('end', () => {
      if (busy >= service.slots(Date.now() - started)) {
        refusedAt.push(Date.now() - started);
        res.writeHead(503, { 'retry-after': '1' });
        res.end('Service busy. Please retry later.');
        return;
      }
      busy++;
      const result = decode(wavFrom(Buffer.concat(parts)));
      served.push(numbersIn(result.text));
      setTimeout(() => {
        busy--;
        res.writeHead(200, { 'content-type': 'application/json' });
        res.end(JSON.stringify(result));
      }, service.answerMs(served.length));
    });
  });
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  const client = new TranscriptionClient({
    serviceUrl: `http://127.0.0.1:${(server.address() as { port: number }).port}`, audioFormat: 'wav',
  });
  const segments: TranscriptSegment[] = [];
  const shownAt: number[] = [];
  const sink: TranscriptSink = {
    segment: (s) => { segments.push(s); },
    draft: (s) => { if (s.text) shownAt.push(Date.now() - started); },
    finalize: async () => {},
  };
  const lane = createGmeetPipeline({
    transcribe: (pcm, prompt, hint) => client.transcribe(pcm, hint?.language, prompt),
    sttPressure: client.pressure(), sink, reconfirmSec: 10, coverageLogIntervalMs: 0, finalPassMs: STOP_BUDGET_MS,
    config: { pauseFinalMs: 700, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1, pipelineDrafts },
  });
  let spoken = 0;
  const speak = async (amplitude: number, sec: number) => {
    for (let i = 0; i < sec * 10; i++) { lane.feedAudio(0, 'Ann', new Float32Array(FRAME).fill(amplitude), Date.now()); await sleep(100); }
  };
  for (let s = 0; s < say.sentences; s++) {
    for (let i = 0; i < say.numbers; i++) await speak((FIRST + spoken++) / 1000, NUMBER_SEC);
    if (say.pauseSec) await speak(0, say.pauseSec);
  }
  const stopAt = Date.now();
  await Promise.race([lane.dispose(), sleep(STOP_BUDGET_MS).then(() => lane.abandon())]);
  const tookMs = Date.now() - stopAt;
  const result = {
    spoken, said: [...segments].sort((a, b) => a.start - b.start).flatMap((s) => numbersIn(s.text)), served, refusedAt, shownAt, tookMs, stoppedAt: stopAt - started,
    missingSec: lane.missingRanges().reduce((n, r) => n + (r.endMs - r.startMs) / 1000, 0),
  };
  server.closeAllConnections();
  server.close();
  await sleep(60_000);                          // what is left of this note must not run into the next one
  return result;
}
/** The numbers as a reader sees them: segments are shown by their start time. */
const inOrder = (n: number) => Array.from({ length: n }, (_, i) => i).join();

// ── a service that refuses more requests than it takes ──
for (const pipelineDrafts of [false, true]) {
  const seconds = pipelineDrafts ? [2, 18, 7, 11, 4, 14] : [3, 22, 9, 14, 5, 18];
  const r = await note({ slots: () => 2, answerMs: (n) => seconds[n % 6] * 1000 }, { sentences: 6, numbers: 10, pauseSec: 1 }, pipelineDrafts);
  const label = pipelineDrafts ? 'pipelined drafts' : 'a voice note';
  const facts = `answered ${r.served.length}, refused ${r.refusedAt.length}, stop took ${r.tookMs} ms, missing ${r.missingSec} s`;
  check(`${label}: the service refused more than half`, r.refusedAt.length > r.served.length, facts);
  check(`${label}: every word is there, once and in order`, r.said.join() === inOrder(r.spoken) && r.missingSec === 0, `${facts}: ${r.said}`);
  check(`${label}: the stop keeps its budget`, r.tookMs <= STOP_BUDGET_MS + 10, facts);
}

// ── one slot, slower than the time after which a window is sent again ──
{
  const r = await note({ slots: () => 1, answerMs: () => 14_000 }, { sentences: 1, numbers: 2, pauseSec: 20 });
  check('the answer to a window counts though the window was sent again meanwhile',
    r.said.join() === inOrder(2) && r.refusedAt.length > 0 && r.shownAt[0] < 17_000, `shown at ${r.shownAt[0]} ms: ${r.said}`);
}

// ── a service that takes nothing for a while ──
{
  const back = 150_000;
  const r = await note({ slots: (ms) => (ms < 10_000 || ms > back ? 2 : 0), answerMs: () => 1000 }, { sentences: 60, numbers: 10, pauseSec: 0 });
  check('after an outage every word is there, once and in order', r.said.join() === inOrder(r.spoken) && r.missingSec === 0, `missing ${r.missingSec} s: ${r.said}`);
  const resumed = r.shownAt.find((ms) => ms > back) ?? Infinity;
  check('… text comes again within seconds', resumed - back < 10_000, `${resumed - back} ms`);
  const asked = r.refusedAt.filter((ms) => ms < back).length;
  check('… and meanwhile one request a second asks at most', asked <= (back - 10_000) / 1000 + 2, String(asked));
}
{
  const r = await note({ slots: () => 0, answerMs: () => 0 }, { sentences: 80, numbers: 10, pauseSec: 0 });
  check('a service that never answers: all of it is recorded as missing', r.said.length === 0 && Math.abs(r.missingSec - 400) < 1, `${r.missingSec} s`);
  check('… and the stop keeps its budget', r.tookMs <= STOP_BUDGET_MS + 10, `${r.tookMs} ms`);
}

if (failed) { console.error(`\n❌ refusing-stt: ${failed} check(s) failed`); process.exit(1); }
console.log('\n✅ refusing-stt: a refused window is sent again until it is answered, and what is left is recorded');
process.exit(0);
