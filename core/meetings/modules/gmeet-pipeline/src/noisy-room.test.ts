/**
 * Meetings in a noisy room, simulated on a fake clock: loud and quiet phrases, pauses of 0.5 to 8 s, a
 * microphone that never goes silent. Every word is its own stretch of samples and the fake STT answers
 * with exactly the words whose audio it was sent, so a word missing from the finals was never sent in
 * a request whose answer became final.
 * Two people in turn are counted too: a word pair of theirs is in the wrong order when the finals put it
 * the other way round than it was said, with coughs and key clicks in the pauses, and with a speech
 * service that answers real start times, zeros or none.
 * The sets run as Meet and as Zoom feed the lane (FEED): silent frames dropped, their own turn gaps.
 * Known and not in the sets: quiet speech on Zoom at the gate's own level (RMS 0.0013 to 0.0014) keeps more
 * words than BASE, in a worse order.
 * `repeated` is a word printed in two finals. One room has phrases of up to 21 s and an STT that takes a
 * second to answer: that is where a phrase is cut by its length.
 * `wrongName` counts the words shown under the name of a person whose microphone only heard them: in the
 * neighbours sets each microphone picks up the other person's voice, a little louder than its noise. 'Under a loud voice' is the other side:
 * quiet words of one's own while the other person talks loudly must not be taken for their voice.
 * `loudWrong` counts only the words said loudly: the quiet ones BASE loses are in no pair of its own.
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
type Most = Record<string, { lost: number; repeated: number; wrongOrder: number; loudWrong: number; wrongName?: number }>;
const BASE: Most = {
  'raw, one person': { lost: 689, repeated: 215, wrongOrder: 0, loudWrong: 0 },
  'raw, long phrases, slow STT': { lost: 113, repeated: 283, wrongOrder: 0, loudWrong: 0 },
  'meet, one person': { lost: 732, repeated: 119, wrongOrder: 0, loudWrong: 0 },
  'meet, long phrases, slow STT': { lost: 5, repeated: 211, wrongOrder: 0, loudWrong: 0 },
  'meet, steady': { lost: 636, repeated: 70, wrongOrder: 2573, loudWrong: 1573 },
  'meet, coughs': { lost: 464, repeated: 74, wrongOrder: 2438, loudWrong: 1697 },
  'meet, clicks': { lost: 540, repeated: 58, wrongOrder: 2188, loudWrong: 1108 },
  'meet, coughs, no starts': { lost: 464, repeated: 74, wrongOrder: 2438, loudWrong: 1697 },
  'meet, clicks, no starts': { lost: 540, repeated: 58, wrongOrder: 2188, loudWrong: 1108 },
  'meet, neighbours': { lost: 784, repeated: 116, wrongOrder: 3854, loudWrong: 2592, wrongName: 1821 },
  'meet, under a loud voice': { lost: 2147, repeated: 133, wrongOrder: 6115, loudWrong: 1906 },
  'zoom, one person': { lost: 697, repeated: 120, wrongOrder: 0, loudWrong: 0 },
  'zoom, long phrases, slow STT': { lost: 5, repeated: 217, wrongOrder: 0, loudWrong: 0 },
  'zoom, steady': { lost: 625, repeated: 74, wrongOrder: 2573, loudWrong: 1573 },
  'zoom, coughs': { lost: 436, repeated: 76, wrongOrder: 2477, loudWrong: 1736 },
  'zoom, clicks': { lost: 512, repeated: 62, wrongOrder: 2260, loudWrong: 1180 },
  'zoom, coughs, no starts': { lost: 436, repeated: 76, wrongOrder: 2477, loudWrong: 1736 },
  'zoom, clicks, no starts': { lost: 512, repeated: 62, wrongOrder: 2260, loudWrong: 1180 },
  'zoom, neighbours': { lost: 726, repeated: 136, wrongOrder: 4428, loudWrong: 3054, wrongName: 2105 },
  'zoom, under a loud voice': { lost: 2057, repeated: 136, wrongOrder: 6522, loudWrong: 1999 },
};
const NOW: Most = {
  'raw, one person': { lost: 502, repeated: 0, wrongOrder: 0, loudWrong: 0 },
  'raw, long phrases, slow STT': { lost: 10, repeated: 0, wrongOrder: 0, loudWrong: 0 },
  'meet, one person': { lost: 632, repeated: 0, wrongOrder: 0, loudWrong: 0 },
  'meet, long phrases, slow STT': { lost: 6, repeated: 1, wrongOrder: 0, loudWrong: 0 },
  'meet, steady': { lost: 628, repeated: 0, wrongOrder: 1067, loudWrong: 684 },
  'meet, coughs': { lost: 459, repeated: 5, wrongOrder: 1201, loudWrong: 838 },
  'meet, clicks': { lost: 503, repeated: 8, wrongOrder: 919, loudWrong: 287 },
  'meet, coughs, no starts': { lost: 459, repeated: 5, wrongOrder: 1201, loudWrong: 838 },
  'meet, clicks, no starts': { lost: 503, repeated: 8, wrongOrder: 919, loudWrong: 287 },
  'meet, neighbours': { lost: 760, repeated: 0, wrongOrder: 1158, loudWrong: 757, wrongName: 1300 },
  'meet, under a loud voice': { lost: 2151, repeated: 0, wrongOrder: 5101, loudWrong: 1318 },
  'zoom, one person': { lost: 598, repeated: 0, wrongOrder: 0, loudWrong: 0 },
  'zoom, long phrases, slow STT': { lost: 5, repeated: 1, wrongOrder: 0, loudWrong: 0 },
  'zoom, steady': { lost: 617, repeated: 0, wrongOrder: 1067, loudWrong: 684 },
  'zoom, coughs': { lost: 425, repeated: 5, wrongOrder: 1258, loudWrong: 877 },
  'zoom, clicks': { lost: 478, repeated: 8, wrongOrder: 919, loudWrong: 287 },
  'zoom, coughs, no starts': { lost: 425, repeated: 5, wrongOrder: 1258, loudWrong: 877 },
  'zoom, clicks, no starts': { lost: 478, repeated: 8, wrongOrder: 919, loudWrong: 287 },
  'zoom, neighbours': { lost: 702, repeated: 0, wrongOrder: 1596, loudWrong: 1195, wrongName: 1547 },
  'zoom, under a loud voice': { lost: 2059, repeated: 0, wrongOrder: 5458, loudWrong: 1369 },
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

type Person = { pcm: Float32Array; words: { at: number; id: number; loud: boolean; peak: number }[] };
/** What the speech service says about where its first words are: the truth, 0, nothing, a moment 0.3 ms before
 *  the draft's own start, or the truth after an empty segment at the cough. */
type Starts = 'real' | 'zero' | 'none' | 'edge' | 'blank first';
/** How a platform feeds the lane. The Meet capture (and the gate in front of every lane) hands over 4096
 *  samples at a time and drops those whose peak is at most 0.005; `raw` is every frame. */
const FEED = { raw: { size: 1024, gate: false, gapMs: 5000 }, meet: { size: 4096, gate: true, gapMs: undefined }, zoom: { size: 4096, gate: true, gapMs: 2000 } };
type Platform = keyof typeof FEED;
type Sound = 'steady' | 'coughs' | 'clicks' | 'neighbours' | 'under a loud voice';
/** A word heard in another person's microphone has its own number: the word's, and this. */
const NEIGHBOUR = 100_000;
const ROOM = 0.002;
const addNoise = (pcm: Float32Array, level: number, rand: () => number) => { for (let i = 0; i < pcm.length; i++) pcm[i] = level * Math.sqrt(3) * (2 * rand() - 1); };
const addWord = (p: Person, at: number, peak: number, id: number) => { for (let i = 0; i < WORD; i++) p.pcm[at + i] += peak * Math.sin(i * 0.12); p.words.push({ at, id, peak, loud: peak > 0.04 }); };
const addCough = (p: Person, at: number, rand: () => number, seconds = 0.5) => { for (let i = 0; i < seconds * SR; i++) p.pcm[at + i] += 0.05 * (2 * rand() - 1); };

interface Room { words: [number, number]; quietShare: number; noises: number[]; latencyMs?: number }
const NOISY: Room = { words: [3, 10], quietShare: 0.35, noises: [0.0015, 0.002, 0.003, 0.004] };
const LONG: Room = { words: [15, 60], quietShare: 0, noises: [0.0002], latencyMs: 1000 };   // phrases of up to 21 s

/** One person with loud and quiet phrases. */
async function monologue(seed: number, on: Platform, room = NOISY) {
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
  return hold([a], 'real', on, room.latencyMs);
}

/** Two people in turn, each with their own microphone; while one is silent theirs may cough or click. */
async function dialogue(seed: number, sound: Sound, answers: Starts, on: Platform) {
  const rand = rng(1000 + seed), between = (a: number, b: number) => a + (b - a) * rand();
  const people: Person[] = [0, 1].map(() => ({ pcm: new Float32Array(SECONDS * SR), words: [] }));
  const noise = [0.0015, 0.002, 0.003][Math.floor(rand() * 3)];
  for (const p of people) addNoise(p.pcm, noise, rand);
  let id = 0;
  for (let at = SR, who = 0; at < SECONDS * SR - 14 * SR;) {
    if (rand() < 0.8) who = 1 - who;
    const p = people[who], other = people[1 - who], from = at;
    const peak = Math.SQRT2 * (rand() < 0.2 ? noise * between(2.6, 3.6) : 0.06);
    const uneven = sound === 'neighbours' || sound === 'under a loud voice';   // louder and softer words, longer and shorter pauses
    for (let w = Math.floor(between(3, 16)); w > 0; w--) { addWord(p, at, uneven ? peak * between(0.5, 1.5) : peak, id++); at += WORD + Math.round((uneven ? between(0.02, 0.2) : 0.05) * SR); }
    if (sound === 'neighbours' && peak === Math.SQRT2 * 0.06) {
      const share = noise * between(1.5, 3.5) / 0.06, late = Math.round(between(-0.2, 0.2) * SR);
      for (const w of p.words.filter((x) => x.at >= from)) addWord(other, w.at + late, share * w.peak, NEIGHBOUR + w.id);
    }
    if (sound === 'under a loud voice' && peak === Math.SQRT2 * 0.06 && at - from > 2 * SR) {
      const low = Math.SQRT2 * noise * between(2.6, 3.6);
      for (let w = Math.floor(between(3, 7)), t = from + Math.round(between(0.2, 1) * SR); w > 0 && t + WORD < at; w--) { addWord(other, t, low * between(0.7, 1.4), id++); t += WORD + Math.round(between(0.02, 0.2) * SR); }
    }
    if (sound === 'coughs' && rand() < 0.5) addCough(other, Math.round(between(from, at)), rand);
    if (sound === 'clicks') for (let c = from + SR; c < at; c += Math.round(between(0.3, 2) * SR)) for (let i = 0; i < 0.1 * SR; i++) other.pcm[c + i] += 0.03 * (2 * rand() - 1);
    at += Math.round(between(0.3, 5) * SR);
  }
  return hold(people, answers, on);
}

/** Feeds everyone's microphone to the lane, frame by frame, and looks at what became final. */
async function hold(people: Person[], answers: Starts, on: Platform = 'raw', latencyMs = 400) {
  // The words are found again by their samples: the middle half of a word must be in the request.
  const heads = new Map<number, { id: number; tail: number }>(), saidAt = new Map<number, number>();
  for (const p of people) for (const w of p.words) { heads.set(p.pcm[w.at + WORD / 4], { id: w.id, tail: p.pcm[w.at + WORD * 0.75] }); if (w.id < NEIGHBOUR) saidAt.set(w.id, w.at / SR); }
  const feed = FEED[on], T0 = Date.now();
  const said = (audio: Float32Array, start: number): number | undefined => {
    if (answers === 'zero') return 0;
    if (answers === 'none') return undefined;
    if (answers !== 'edge') return start;
    const c = people.findIndex((x) => x.pcm.indexOf(audio[0]) >= 0), p = people[c], from = T0 + p.pcm.indexOf(audio[0]) / 16;
    const draft = [...draftAt].filter(([t, who]) => who === `Person ${c}` && t > from + 1000).map(([t]) => t).sort((a, b) => a - b)[0];
    return draft === undefined ? start : (draft - 0.3 - from) / 1000;
  };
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
    return { text, language: 'en', duration: audio.length / SR, segments: text ? [...(answers === 'blank first' ? [{ start: 0.5, end: 1, text: ' ' }] : []), { start: said(audio, start), end, text }] : [] } as never;
  };
  const finals = new Map<string, { text: string; start: number }>(), open = new Set<string>(), draftAt = new Map<number, string>();
  const lane = createGmeetPipeline({ transcribe, config: on === 'zoom' ? { ...LOW, callbackStampedFrames: true } : LOW, reconfirmSec: 10, onsetGapMs: feed.gapMs, sink: {
    segment(s: TranscriptSegment) { finals.set(s.segment_id, { text: s.text, start: s.start }); open.delete(s.segment_id); },
    // An empty draft withdraws its id: the collector deletes the row, also a final one.
    draft(s: TranscriptSegment) { if (s.text.trim()) { open.add(s.segment_id); draftAt.set(s.start * 1000, s.speaker ?? ''); } else { open.delete(s.segment_id); finals.delete(s.segment_id); } },
    finalize() {},
  } });
  const length = people[0].pcm.length;
  const tick = async () => { clock.tick(FRAME / SR * 1000); await turnOfTheLoop(); };
  for (let i = 0; i + FRAME <= length; i += FRAME) {
    if (i % feed.size === 0) people.forEach((p, c) => {
      const pcm = p.pcm.slice(i, i + feed.size);
      if (!feed.gate || pcm.some((x) => Math.abs(x) > 0.005)) lane.feedAudio(c, `Person ${c}`, pcm, T0 + i / 16);
    });
    await tick();
  }
  let done = false; void lane.dispose().then(() => { done = true; });
  for (let n = 0; !done && n < 5000; n++) await tick();
  /** When the final that holds each word starts, in seconds from the start of the meeting. */
  const startOf = new Map<number, number>(); let wrongName = 0, repeated = 0;
  for (const f of finals.values()) for (const w of f.text.match(/\d+/g) ?? []) if (+w >= NEIGHBOUR) wrongName++; else if (startOf.has(+w)) repeated++; else startOf.set(+w, f.start - T0 / 1000);
  // Two words of different people, shown in the other order than they were said.
  let wrongOrder = 0, loudWrong = 0;
  if (people.length === 2) for (const a of people[0].words) for (const b of people[1].words) {
    const x = startOf.get(a.id), y = startOf.get(b.id);
    if (x !== undefined && y !== undefined && (a.at - b.at) * (x - y) < 0) { wrongOrder++; if (a.loud && b.loud) loudWrong++; }
  }
  return { words: saidAt.size, lost: [...saidAt.keys()].filter((id) => !startOf.has(id)).length, repeated, wrongOrder, loudWrong, wrongName, openDrafts: [...open].filter((id) => !finals.has(id)).length, unfinished: done ? 0 : 1, startOf, saidAt };
}

const clock = fakeClock(1_700_000_000_000);
const problems: string[] = [];
async function meetings(name: string, count: number, one: (seed: number) => ReturnType<typeof hold>) {
  const most = NOW[name];
  const total = { words: 0, lost: 0, repeated: 0, wrongOrder: 0, loudWrong: 0, wrongName: 0, openDrafts: 0, unfinished: 0 };
  for (let seed = 1; seed <= count; seed++) { const r = await one(seed); for (const k of Object.keys(total) as (keyof typeof total)[]) total[k] += r[k]; }
  console.log(`  ${name}, ${count} meetings: ${JSON.stringify(total)}, before: ${JSON.stringify(BASE[name])}, at most ${JSON.stringify(most)}`);
  if (total.lost > most.lost) problems.push(`${name}: lost ${total.lost} words, at most ${most.lost}`);
  if (total.repeated > most.repeated) problems.push(`${name}: repeated ${total.repeated} words, at most ${most.repeated}`);
  if (total.wrongOrder > most.wrongOrder) problems.push(`${name}: ${total.wrongOrder} pairs in the wrong order, at most ${most.wrongOrder}`);
  if (total.loudWrong > most.loudWrong) problems.push(`${name}: ${total.loudWrong} pairs of loud words in the wrong order, at most ${most.loudWrong}`);
  if (total.wrongName > (most.wrongName ?? 0)) problems.push(`${name}: ${total.wrongName} words under another person's name, at most ${most.wrongName}`);
  if (total.openDrafts) problems.push(`${name}: ${total.openDrafts} draft(s) never became final`);
  if (total.unfinished) problems.push(`${name}: ${total.unfinished} meeting(s) did not finish`);
}
await meetings('raw, one person', 80, (seed) => monologue(seed, 'raw'));
await meetings('raw, long phrases, slow STT', 80, (seed) => monologue(seed, 'raw', LONG));
for (const on of ['meet', 'zoom'] as const) {
  await meetings(`${on}, one person`, 40, (seed) => monologue(seed, on));
  await meetings(`${on}, long phrases, slow STT`, 40, (seed) => monologue(seed, on, LONG));
  for (const sound of ['steady', 'coughs', 'clicks'] as const) await meetings(`${on}, ${sound}`, 20, (seed) => dialogue(seed, sound, 'real', on));
  for (const sound of ['coughs', 'clicks'] as const) await meetings(`${on}, ${sound}, no starts`, 20, (seed) => dialogue(seed, sound, seed % 2 ? 'zero' : 'none', on));
  for (const sound of ['neighbours', 'under a loud voice'] as const) await meetings(`${on}, ${sound}`, 40, (seed) => dialogue(seed, sound, 'real', on));
}

// Where a final starts decides its place among the other people's. A phrase is six words, so 2.1 s.
const LOUD = 0.085, QUIET = 0.0085;
async function scene(seconds: number, phrases: { who: number; at: number; peak: number }[], coughs: number[], answers: Starts, on: Platform = 'raw', ticks = false, coughSec = 0.5) {
  const rand = rng(7), people: Person[] = [0, 1].map(() => ({ pcm: new Float32Array(seconds * SR), words: [] }));
  for (const p of people) addNoise(p.pcm, ROOM, rand);
  phrases.forEach((x, n) => { for (let w = 0; w < 6; w++) addWord(people[x.who], Math.round((x.at + w * 0.35) * SR), x.peak, n * 6 + w); });
  if (ticks) for (let i = 0; i < people[0].pcm.length; i += 5 * 4096) people[0].pcm[i] = 0.006;
  for (const at of coughs) addCough(people[0], Math.round(at * SR), rand, coughSec);
  return hold(people, answers, on);
}
const ASKED = [{ who: 0, at: 1, peak: LOUD }, { who: 1, at: 10, peak: LOUD }, { who: 0, at: 22, peak: LOUD }];
for (const on of ['raw', 'meet', 'zoom'] as const) for (const answers of ['real', 'zero', 'none', 'blank first'] as const) {
  // One speaks; the other asks; the first answers. One cough in between, or one every 4 s with a
  // tick just over the gate every 1.3 s: that keeps the turn open while the silence between is dropped.
  // One cough of 1.2 s is long enough to be a phrase: only its answer, without words, tells it from one.
  for (const [what, coughs, ticks, coughSec] of [['a cough', [6], false], ['a long cough', [5], false, 1.2], ['coughs', [5, 9, 13, 17], false], ['coughs and ticks', [5, 9, 13, 17], true]] as [string, number[], boolean, number?][]) {
    const a = await scene(34, ASKED, coughs, answers, on, ticks, coughSec);
    const [asked, answered] = [a.startOf.get(6), a.startOf.get(12)];
    console.log(`  ${on}, ${what}, starts ${answers}: question at ${asked?.toFixed(2)}, answer at ${answered?.toFixed(2)}`);
    if (!(answered! > asked!)) problems.push(`${on}, ${what}, starts ${answers}: the answer stands before its question`);
  }
}
for (const answers of ['real', 'zero', 'none'] as const) {
  for (const [what, at, next, length, coughs] of [['a quiet phrase', 8, 14, 24, []], ['a quiet phrase, a cough after the loud one', 8, 14, 24, [16.6]], ['a quiet phrase at the end of a 35 s gap', 30, 38, 50, []]] as [string, number, number, number, number[]][]) {
    const q = await scene(length, [{ who: 0, at: 1, peak: LOUD }, { who: 0, at, peak: QUIET }, { who: 0, at: next, peak: LOUD }], coughs, answers);
    const off = q.startOf.get(6)! - at;
    console.log(`  ${what}, starts ${answers}: its final starts ${off.toFixed(2)} s from its first word`);
    if (!(Math.abs(off) <= 0.3)) problems.push(`${what}, starts ${answers}: its final starts ${off.toFixed(2)} s off`);
  }
}
// The id of a final is its start in whole milliseconds: a start a fraction before the draft's is the same row.
const edge = await scene(34, ASKED, [5, 9, 13, 17], 'edge');
console.log(`  a start 0.3 ms before the draft's: ${edge.lost} words lost`);
if (edge.lost) problems.push(`a start 0.3 ms before the draft's: ${edge.lost} words lost`);
clock.restore();
if (problems.length) { console.error(`❌ noisy-room: ${problems.join('; ')}`); process.exit(1); }
console.log('✅ noisy-room: no more words lost, finals in the order they were said, no draft left open');
