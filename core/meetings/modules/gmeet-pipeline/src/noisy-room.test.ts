/**
 * Meetings in a noisy room, simulated on a fake clock: loud and quiet phrases, pauses of 0.5 to 8 s, a
 * microphone that never goes silent. Every word is its own stretch of samples and the fake STT answers
 * with exactly the words whose audio it was sent, so a word missing from the finals was never sent in
 * a request whose answer became final.
 * Two people in turn are counted too: a word pair of theirs is in the wrong order when the finals put it
 * the other way round than it was said, with coughs and key clicks in the pauses, and with a speech
 * service that answers real start times, zeros or none.
 *
 * The meetings are seeded: the same ones run every time. BASE is what the pipeline lost on them before a
 * group could close over room noise (commit f9a2b9338); NOW is what it loses since.
 *   npx tsx src/noisy-room.test.ts
 */
import { createGmeetPipeline } from './gmeet-pipeline.js';
import { setLogger } from './log.js';
import type { TranscriptSegment } from './contracts/transcript-v1.js';

setLogger(() => {});
const SR = 16000, FRAME = 1024, WORD = 0.3 * SR, SECONDS = 120;
type Most = Record<string, { lost: number; repeated: number; wrongOrder: number }>;
const BASE: Most = {
  'one person': { lost: 689, repeated: 215, wrongOrder: 0 },
  'long phrases, slow STT': { lost: 113, repeated: 283, wrongOrder: 0 },
  'steady': { lost: 312, repeated: 76, wrongOrder: 6291 },
  'coughs': { lost: 220, repeated: 75, wrongOrder: 5943 },
  'clicks': { lost: 234, repeated: 74, wrongOrder: 5148 },
  'coughs, no starts': { lost: 220, repeated: 75, wrongOrder: 5943 },
  'clicks, no starts': { lost: 234, repeated: 74, wrongOrder: 5148 },
};
const NOW: Most = {
  'one person': { lost: 501, repeated: 0, wrongOrder: 0 },
  'long phrases, slow STT': { lost: 10, repeated: 0, wrongOrder: 0 },
  'steady': { lost: 223, repeated: 9, wrongOrder: 3555 },
  'coughs': { lost: 163, repeated: 4, wrongOrder: 2715 },
  'clicks': { lost: 163, repeated: 3, wrongOrder: 2781 },
  'coughs, no starts': { lost: 163, repeated: 4, wrongOrder: 3292 },
  'clicks, no starts': { lost: 163, repeated: 3, wrongOrder: 3141 },
};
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

type Person = { pcm: Float32Array; words: { at: number; id: number }[] };
type Starts = 'real' | 'zero' | 'none';
type Sound = 'steady' | 'coughs' | 'clicks';
const ROOM = 0.002;
const addNoise = (pcm: Float32Array, level: number, rand: () => number) => { for (let i = 0; i < pcm.length; i++) pcm[i] = level * Math.sqrt(3) * (2 * rand() - 1); };
const addWord = (p: Person, at: number, peak: number, id: number) => { for (let i = 0; i < WORD; i++) p.pcm[at + i] += peak * Math.sin(i * 0.12); p.words.push({ at, id }); };
const addCough = (p: Person, at: number, rand: () => number) => { for (let i = 0; i < 0.5 * SR; i++) p.pcm[at + i] += 0.05 * (2 * rand() - 1); };

interface Room { words: [number, number]; quietShare: number; noises: number[]; latencyMs?: number }
const NOISY: Room = { words: [3, 10], quietShare: 0.35, noises: [0.0015, 0.002, 0.003, 0.004] };
const LONG: Room = { words: [15, 60], quietShare: 0, noises: [0.0002], latencyMs: 1000 };   // phrases of up to 21 s

/** One person with loud and quiet phrases. */
async function monologue(seed: number, room: Room) {
  const rand = rng(seed), between = (a: number, b: number) => a + (b - a) * rand();
  const noise = room.noises[Math.floor(rand() * room.noises.length)];
  const a: Person = { pcm: new Float32Array(SECONDS * SR), words: [] };
  addNoise(a.pcm, noise, rand);
  for (let at = SR; at < a.pcm.length - (room.words[1] * 0.35 + 8) * SR;) {
    const quiet = rand() < room.quietShare;
    const peak = Math.SQRT2 * (quiet ? noise * between(2.6, 3.6) : 0.06);
    for (let w = Math.floor(between(...room.words)); w > 0; w--) { addWord(a, at, peak, a.words.length); at += WORD + 0.05 * SR; }
    at += Math.round(between(0.5, 8) * SR);
  }
  return hold([a], 'real', room.latencyMs);
}

/** Two people in turn, each with their own microphone; while one is silent theirs may cough or click. */
async function dialogue(seed: number, sound: Sound, answers: Starts) {
  const rand = rng(1000 + seed), between = (a: number, b: number) => a + (b - a) * rand();
  const people: Person[] = [0, 1].map(() => ({ pcm: new Float32Array(SECONDS * SR), words: [] }));
  const noise = [0.0015, 0.002, 0.003][Math.floor(rand() * 3)];
  for (const p of people) addNoise(p.pcm, noise, rand);
  let id = 0;
  for (let at = SR, who = 0; at < SECONDS * SR - 14 * SR;) {
    if (rand() < 0.8) who = 1 - who;
    const p = people[who], other = people[1 - who], from = at;
    const peak = Math.SQRT2 * (rand() < 0.2 ? noise * between(2.6, 3.6) : 0.06);
    for (let w = Math.floor(between(3, 16)); w > 0; w--) { addWord(p, at, peak, id++); at += WORD + 0.05 * SR; }
    if (sound === 'coughs' && rand() < 0.5) addCough(other, Math.round(between(from, at)), rand);
    if (sound === 'clicks') for (let c = from + SR; c < at; c += Math.round(between(0.3, 2) * SR)) for (let i = 0; i < 0.1 * SR; i++) other.pcm[c + i] += 0.03 * (2 * rand() - 1);
    at += Math.round(between(0.3, 5) * SR);
  }
  return hold(people, answers);
}

/** Feeds everyone's microphone to the lane, frame by frame, and looks at what became final. */
async function hold(people: Person[], answers: Starts, latencyMs = 400) {
  // The words are found again by their samples: the middle half of a word must be in the request.
  const heads = new Map<number, { id: number; tail: number }>(), saidAt = new Map<number, number>();
  for (const p of people) for (const w of p.words) { heads.set(p.pcm[w.at + WORD / 4], { id: w.id, tail: p.pcm[w.at + WORD * 0.75] }); saidAt.set(w.id, w.at / SR); }
  const transcribe = async (audio: Float32Array) => {
    const heard: number[] = []; let start = 0, end = 0;
    for (let i = 0; i + WORD / 2 < audio.length; i++) {
      const w = heads.get(audio[i]);
      if (!w || audio[i + WORD / 2] !== w.tail) continue;
      if (!heard.length) start = Math.max(0, (i - WORD / 4) / SR);
      heard.push(w.id); end = (i + WORD * 0.75) / SR;
    }
    await new Promise((r) => setTimeout(r, latencyMs));
    const text = heard.map((id) => `word${id}`).join(' ');
    return { text, language: 'en', duration: audio.length / SR, segments: text ? [{ start: answers === 'real' ? start : answers === 'zero' ? 0 : undefined, end, text }] : [] } as never;
  };
  const finals = new Map<string, { text: string; start: number }>(), open = new Set<string>();
  const lane = createGmeetPipeline({ transcribe, config: LOW, reconfirmSec: 10, onsetGapMs: 5000, sink: {
    segment(s: TranscriptSegment) { finals.set(s.segment_id, { text: s.text, start: s.start }); open.delete(s.segment_id); },
    draft(s: TranscriptSegment) { if (s.text.trim()) open.add(s.segment_id); else open.delete(s.segment_id); },
    finalize() {},
  } });
  const T0 = Date.now(), length = people[0].pcm.length;
  const tick = async () => { clock.tick(FRAME / SR * 1000); await turnOfTheLoop(); };
  for (let i = 0; i + FRAME <= length; i += FRAME) { people.forEach((p, c) => lane.feedAudio(c, `Person ${c}`, p.pcm.slice(i, i + FRAME), Date.now())); await tick(); }
  let done = false; void lane.dispose().then(() => { done = true; });
  for (let n = 0; !done && n < 5000; n++) await tick();
  /** When the final that holds each word starts, in seconds from the start of the meeting. */
  const startOf = new Map<number, number>(); let repeated = 0;
  for (const f of finals.values()) for (const w of f.text.match(/\d+/g) ?? []) if (startOf.has(+w)) repeated++; else startOf.set(+w, f.start - T0 / 1000);
  // Two words of different people, shown in the other order than they were said.
  let wrongOrder = 0;
  if (people.length === 2) for (const a of people[0].words) for (const b of people[1].words) {
    const x = startOf.get(a.id), y = startOf.get(b.id);
    if (x !== undefined && y !== undefined && (a.at - b.at) * (x - y) < 0) wrongOrder++;
  }
  return { words: saidAt.size, lost: [...saidAt.keys()].filter((id) => !startOf.has(id)).length, repeated, wrongOrder, openDrafts: [...open].filter((id) => !finals.has(id)).length, unfinished: done ? 0 : 1, startOf, saidAt };
}

const clock = fakeClock(1_700_000_000_000);
const problems: string[] = [];
async function meetings(name: string, count: number, one: (seed: number) => ReturnType<typeof hold>) {
  const most = NOW[name];
  const total = { words: 0, lost: 0, repeated: 0, wrongOrder: 0, openDrafts: 0, unfinished: 0 };
  for (let seed = 1; seed <= count; seed++) { const r = await one(seed); for (const k of Object.keys(total) as (keyof typeof total)[]) total[k] += r[k]; }
  console.log(`  ${name}, ${count} meetings: ${JSON.stringify(total)}, before: ${JSON.stringify(BASE[name])}, at most ${JSON.stringify(most)}`);
  if (total.lost > most.lost) problems.push(`${name}: lost ${total.lost} words, at most ${most.lost}`);
  if (total.repeated > most.repeated) problems.push(`${name}: repeated ${total.repeated} words, at most ${most.repeated}`);
  if (total.wrongOrder > most.wrongOrder) problems.push(`${name}: ${total.wrongOrder} pairs in the wrong order, at most ${most.wrongOrder}`);
  if (total.openDrafts) problems.push(`${name}: ${total.openDrafts} draft(s) never became final`);
  if (total.unfinished) problems.push(`${name}: ${total.unfinished} meeting(s) did not finish`);
}
await meetings('one person', 80, (seed) => monologue(seed, NOISY));
await meetings('long phrases, slow STT', 80, (seed) => monologue(seed, LONG));
for (const sound of ['steady', 'coughs', 'clicks'] as const) await meetings(sound, 15, (seed) => dialogue(seed, sound, 'real'));
for (const sound of ['coughs', 'clicks'] as const) await meetings(`${sound}, no starts`, 15, (seed) => dialogue(seed, sound, seed % 2 ? 'zero' : 'none'));

// Where a final starts decides its place among the other people's. A phrase is six words, so 2.1 s.
const LOUD = 0.085, QUIET = 0.0085;
async function scene(seconds: number, phrases: { who: number; at: number; peak: number }[], cough: number | undefined, answers: Starts) {
  const rand = rng(7), people: Person[] = [0, 1].map(() => ({ pcm: new Float32Array(seconds * SR), words: [] }));
  for (const p of people) addNoise(p.pcm, ROOM, rand);
  phrases.forEach((x, n) => { for (let w = 0; w < 6; w++) addWord(people[x.who], Math.round((x.at + w * 0.35) * SR), x.peak, n * 6 + w); });
  if (cough !== undefined) addCough(people[0], cough * SR, rand);
  return hold(people, answers);
}
for (const answers of ['real', 'zero', 'none'] as const) {
  // One speaks, coughs; the other asks; the first answers.
  const a = await scene(34, [{ who: 0, at: 1, peak: LOUD }, { who: 1, at: 10, peak: LOUD }, { who: 0, at: 22, peak: LOUD }], 6, answers);
  const ok = a.startOf.get(12)! > a.startOf.get(6)!;
  console.log(`  a cough, a question, the answer (starts: ${answers}): question at ${a.startOf.get(6)?.toFixed(2)}, answer at ${a.startOf.get(12)?.toFixed(2)}`);
  if (!ok) problems.push(`starts ${answers}: the answer after a cough stands before its question`);
  for (const [what, at, next, length] of [['a quiet phrase', 8, 14, 24], ['a quiet phrase at the end of a 35 s gap', 30, 38, 50]] as const) {
    const q = await scene(length, [{ who: 0, at: 1, peak: LOUD }, { who: 0, at, peak: QUIET }, { who: 0, at: next, peak: LOUD }], undefined, answers);
    const off = q.startOf.get(6)! - at;
    console.log(`  ${what} (starts: ${answers}): its final starts ${off.toFixed(2)} s from its first word`);
    if (!(Math.abs(off) <= 0.3)) problems.push(`${what}, starts ${answers}: its final starts ${off.toFixed(2)} s off`);
  }
}
clock.restore();
if (problems.length) { console.error(`❌ noisy-room: ${problems.join('; ')}`); process.exit(1); }
console.log('✅ noisy-room: no more words lost, finals in the order they were said, no draft left open');
