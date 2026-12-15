/**
 * Meetings in a noisy room, simulated on a fake clock: loud and quiet phrases, pauses of 0.5 to 8 s, a
 * microphone that never goes silent. Every word is its own stretch of samples and the fake STT answers
 * with exactly the words whose audio it was sent, so a word missing from the finals was never sent in
 * a request whose answer became final.
 *
 * The meetings are seeded: the same ones run every time. BASE is what the pipeline lost on them before a
 * group could close over room noise (commit f9a2b9338); losing more than that is a regression.
 *   npx tsx src/noisy-room.test.ts
 */
import { createGmeetPipeline } from './gmeet-pipeline.js';
import { setLogger } from './log.js';
import type { TranscriptSegment } from './contracts/transcript-v1.js';

setLogger(() => {});
const SR = 16000, FRAME = 1024, WORD = 0.3 * SR, MEETINGS = 80, SECONDS = 120;
const BASE = { lost: 685 };
const LOW = { pauseFinalMs: 500, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1, pipelineDrafts: true, minAudioDuration: 0.75 };

function rng(seed: number) { let a = seed >>> 0; return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
/** A clock the test moves by hand: Date.now, setTimeout and setInterval read it until `restore`. */
function fakeClock(start: number) {
  const real = { now: Date.now, setTimeout: globalThis.setTimeout, setInterval: globalThis.setInterval, clearTimeout: globalThis.clearTimeout, clearInterval: globalThis.clearInterval };
  type Timer = { at: number; every?: number; run: () => void; unref(): Timer; ref(): Timer };
  const timers = new Set<Timer>(); let now = start;
  const add = (run: () => void, ms = 0, every?: number): Timer => {
    const t: Timer = { at: now + Math.max(1, ms), every, run, unref: () => t, ref: () => t };
    timers.add(t); return t;
  };
  const drop = (t: Timer) => { timers.delete(t); };
  Date.now = () => now;
  Object.assign(globalThis, {
    setTimeout: (f: () => void, ms?: number) => add(f, ms), setInterval: (f: () => void, ms?: number) => add(f, ms, Math.max(1, ms ?? 1)),
    clearTimeout: drop, clearInterval: drop,
  });
  return {
    tick(ms: number) {
      const end = now + ms;
      for (;;) {
        const due = [...timers].filter((t) => t.at <= end).sort((a, b) => a.at - b.at)[0];
        if (!due) break;
        now = Math.max(now, due.at);
        if (due.every) due.at = now + due.every; else timers.delete(due);
        due.run();
      }
      now = end;
    },
    restore() { Date.now = real.now; Object.assign(globalThis, { setTimeout: real.setTimeout, setInterval: real.setInterval, clearTimeout: real.clearTimeout, clearInterval: real.clearInterval }); },
  };
}
const turnOfTheLoop = () => new Promise<void>((r) => setImmediate(r));

async function meeting(seed: number) {
  const rand = rng(seed), between = (a: number, b: number) => a + (b - a) * rand();
  const noise = [0.0015, 0.002, 0.003, 0.004][Math.floor(rand() * 4)];
  const pcm = new Float32Array(SECONDS * SR);
  for (let i = 0; i < pcm.length; i++) pcm[i] = noise * Math.sqrt(3) * (2 * rand() - 1);
  const starts: number[] = [];
  for (let at = SR; at < pcm.length - 12 * SR;) {
    const quiet = rand() < 0.35;
    const peak = Math.SQRT2 * (quiet ? noise * between(2.6, 3.6) : 0.06);
    for (let w = Math.floor(between(3, 10)); w > 0; w--) {
      for (let i = 0; i < WORD; i++) pcm[at + i] += peak * Math.sin(i * 0.12);
      starts.push(at); at += WORD + 0.05 * SR;
    }
    at += Math.round(between(0.5, 8) * SR);
  }
  // The words are found again by their samples: the middle half of a word must be in the request.
  const heads = new Map<number, number>();
  starts.forEach((s, id) => heads.set(pcm[s + WORD / 4], id));
  const transcribe = async (audio: Float32Array) => {
    const heard: number[] = []; let end = 0;
    for (let i = 0; i + WORD / 2 < audio.length; i++) {
      const id = heads.get(audio[i]);
      if (id === undefined || audio[i + WORD / 2] !== pcm[starts[id] + WORD * 0.75]) continue;
      heard.push(id); end = (i + WORD * 0.75) / SR;
    }
    await new Promise((r) => setTimeout(r, 400));
    const text = heard.map((id) => `word${id}`).join(' ');
    return { text, language: 'en', duration: audio.length / SR, segments: text ? [{ start: 0, end, text }] : [] } as never;
  };
  const finals = new Map<string, string>(), open = new Set<string>();
  const lane = createGmeetPipeline({ transcribe, config: LOW, reconfirmSec: 10, onsetGapMs: 5000, sink: {
    segment(s: TranscriptSegment) { finals.set(s.segment_id, s.text); open.delete(s.segment_id); },
    draft(s: TranscriptSegment) { if (s.text.trim()) open.add(s.segment_id); else open.delete(s.segment_id); },
    finalize() {},
  } });
  const tick = async () => { clock.tick(FRAME / SR * 1000); await turnOfTheLoop(); };
  for (let i = 0; i + FRAME <= pcm.length; i += FRAME) { lane.feedAudio(0, 'Alice', pcm.slice(i, i + FRAME), Date.now()); await tick(); }
  let done = false; void lane.dispose().then(() => { done = true; });
  for (let n = 0; !done && n < 5000; n++) await tick();
  const text = [...finals.values()].join(' ').split(/\s+/);
  const got = new Set(text);
  return { words: starts.length, lost: starts.filter((_, id) => !got.has(`word${id}`)).length, openDrafts: [...open].filter((id) => !finals.has(id)).length, done };
}

const clock = fakeClock(1_700_000_000_000);
const total = { words: 0, lost: 0, openDrafts: 0, unfinished: 0 };
for (let seed = 1; seed <= MEETINGS; seed++) {
  const r = await meeting(seed);
  total.words += r.words; total.lost += r.lost; total.openDrafts += r.openDrafts; if (!r.done) total.unfinished++;
}
clock.restore();
console.log(`  ${MEETINGS} meetings: ${JSON.stringify(total)}, before: ${JSON.stringify(BASE)}`);
const problems = [
  total.lost > BASE.lost && `lost ${total.lost} words, ${BASE.lost} before`,
  total.openDrafts > 0 && `${total.openDrafts} draft(s) never became final`,
  total.unfinished > 0 && `${total.unfinished} meeting(s) did not finish`,
].filter(Boolean);
if (problems.length) { console.error(`❌ noisy-room: ${problems.join('; ')}`); process.exit(1); }
console.log('✅ noisy-room: no more words lost than before, no draft left open');
