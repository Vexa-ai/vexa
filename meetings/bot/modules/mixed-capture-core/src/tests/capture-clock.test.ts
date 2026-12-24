/**
 * capture-clock — the UTC stamp of each captured buffer, driven with a fake wall clock.
 * The engine's behaviours under test: on-time delivery with jitter, audio lost upstream (no
 * callbacks for a while), a queued burst flushed after a stall, and steady small losses.
 * Run: npx tsx src/capture-clock.test.ts
 */
import { createCaptureClock } from '../capture-clock.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${detail ? ` — ${detail}` : ''}`);
  if (!cond) failed++;
};

const SR = 16_000;
const BUF = 4096;
const BUF_MS = (BUF / SR) * 1000;   // 256 ms

/** Deterministic jitter in [0, maxMs). */
function jitter(seed: number, maxMs: number): () => number {
  let x = seed;
  return () => { x = (x * 1103515245 + 12345) % 2 ** 31; return (x / 2 ** 31) * maxMs; };
}

interface Delivery { audioStartMs: number; arriveMs: number }

/** Run deliveries through a clock; returns stamps with the true UTC of each buffer's audio. */
function run(deliveries: Delivery[]) {
  let wall = 0;
  const clock = createCaptureClock({ sampleRate: SR, now: () => wall });
  return deliveries.map((d) => {
    wall = d.arriveMs;
    const s = clock.stamp(BUF);
    return { ...s, trueMs: d.audioStartMs, errMs: s.tsMs - d.audioStartMs };
  });
}

const T0 = 1_796_925_600_000;
const LATENCY = 40;   // engine's own fixed delivery latency after a buffer fills

console.log('on-time delivery with event-loop jitter');
{
  const j = jitter(7, 150);
  const out = run(Array.from({ length: 600 }, (_, i) => {
    const audioStartMs = T0 + i * BUF_MS;
    return { audioStartMs, arriveMs: audioStartMs + BUF_MS + LATENCY + j() };
  }));
  const maxErr = Math.max(...out.map((o) => Math.abs(o.errMs)));
  check('never re-anchors', out.every((o) => o.resyncedMs === undefined));
  check('stays within 250 ms of UTC', maxErr < 250, `max error ${maxErr.toFixed(0)} ms`);
}

console.log('audio lost upstream: 10 s of buffers never delivered');
{
  const deliveries: Delivery[] = [];
  let audio = T0;
  for (let i = 0; i < 400; i++) {
    if (i === 100) audio += 10_000;   // the engine dropped 10 s; the sample clock never sees it
    deliveries.push({ audioStartMs: audio, arriveMs: audio + BUF_MS + LATENCY });
    audio += BUF_MS;
  }
  const out = run(deliveries);
  const resyncs = out.filter((o) => o.resyncedMs !== undefined);
  const firstFixed = out.findIndex((o, i) => i >= 100 && Math.abs(o.errMs) < 250);
  const tail = out.slice(firstFixed);
  check('re-anchors once', resyncs.length === 1, `${resyncs.length} re-anchors`);
  check('by the lost duration', Math.abs((resyncs[0]?.resyncedMs ?? 0) - 10_000) < 100, `+${resyncs[0]?.resyncedMs?.toFixed(0)} ms`);
  check('within the settle window (≤ 2.5 s of audio after the loss)', firstFixed > 0 && (firstFixed - 100) * BUF_MS <= 2500, `${((firstFixed - 100) * BUF_MS / 1000).toFixed(1)} s`);
  check('then stays on UTC', tail.every((o) => Math.abs(o.errMs) < 250));
}

console.log('queued burst: page stalled 10 s, then the engine flushed every buffer it held');
{
  const deliveries: Delivery[] = [];
  let audio = T0;
  let stallEnd = 0;
  for (let i = 0; i < 400; i++) {
    let arriveMs = audio + BUF_MS + LATENCY;
    if (i === 100) stallEnd = arriveMs + 10_000;
    if (i >= 100 && arriveMs < stallEnd) arriveMs = stallEnd + (i - 100) * 0.1;   // flushed in a burst
    deliveries.push({ audioStartMs: audio, arriveMs });
    audio += BUF_MS;
  }
  const out = run(deliveries);
  check('never re-anchors (no audio was lost)', out.every((o) => o.resyncedMs === undefined));
  check('every stamp is the audio\'s own time', out.every((o) => Math.abs(o.errMs) < 250),
    `max error ${Math.max(...out.map((o) => Math.abs(o.errMs))).toFixed(0)} ms`);
}

console.log('steady small losses: 1 buffer in 12 dropped for 30 minutes (≈ 21 s/min)');
{
  const deliveries: Delivery[] = [];
  const j = jitter(11, 120);
  let audio = T0;
  for (let i = 0; i < 7000; i++) {
    if (i % 12 !== 11) deliveries.push({ audioStartMs: audio, arriveMs: audio + BUF_MS + LATENCY + j() });
    audio += BUF_MS;
  }
  const out = run(deliveries);
  const worst = Math.max(...out.map((o) => -o.errMs));
  check('the deficit stays bounded instead of growing', worst < 1200, `worst behind ${worst.toFixed(0)} ms`);
  check('never ahead of the audio by more than jitter', out.every((o) => o.errMs < 250));
}

console.log('stamps are monotonic and frames never overlap');
{
  const deliveries: Delivery[] = [];
  const j = jitter(3, 200);
  let audio = T0;
  for (let i = 0; i < 2000; i++) {
    if (i % 300 === 299) audio += 4000;
    deliveries.push({ audioStartMs: audio, arriveMs: audio + BUF_MS + LATENCY + j() });
    audio += BUF_MS;
  }
  const out = run(deliveries);
  let ok = true;
  for (let i = 1; i < out.length; i++) if (out[i].tsMs < out[i - 1].tsMs + BUF_MS - 0.001) ok = false;
  check('each stamp ≥ previous stamp + buffer length', ok);
}

if (failed) { console.log(`\n${failed} check(s) failed`); process.exit(1); }
console.log('\nall capture-clock checks passed');
