/**
 * A quiet voice's window goes out only as a final, and its answer is published from its own segments,
 * each timed within the audio sent, or not at all. No word is published twice where it meets the second
 * pass: a reconfirmation stops at a quiet text already published, and whichever of the two comes second
 * over the same audio yields. Through the lane's published output, with an STT that hears any word with
 * a fifth of a second inside the window, padding edges included. (Two loud groups' shared padding is
 * the second pass's own matter and is not checked here.)
 *   npx tsx src/pipeline/tests/quiet-final.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../../index.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const SR = 16000, FRAME = 4096, LOUD = 0.05, QUIET = 0.003;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const LOUD_WORDS = 'egy kettő három négy öt hat hét nyolc'.split(' ');
const QUIET_WORDS = 'alma banán citrom dinnye eper füge gesztenye hagyma'.split(' ');

type Word = { word: string; start: number; end: number };
/** `gapMs`: capture time skips this much after every fourth frame of the part (frames lost or late
 *  inside one turn, each gap too short to start a new one). */
type Part = { level: number; words: string[]; wordSec?: number; pauseAfterMs?: number; gapMs?: number };
/** Voiced syllables, four a second, on a gliding pitch: each part's words in turn, `wordSec` apiece. */
function compose(parts: Part[]) {
  const words: Word[] = [], chunks: Float32Array[] = [];
  let t = 0, phase = 0, n = 0;
  for (const p of parts) {
    const sec = p.words.length * (p.wordSec ?? 0.5);
    p.words.forEach((w, i) => words.push({ word: w, start: t + i * (p.wordSec ?? 0.5), end: t + (i + 1) * (p.wordSec ?? 0.5) }));
    const a = new Float32Array(Math.round(sec * SR));
    for (let i = 0; i < a.length; i++, n++) {
      const tt = n / SR;
      phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * tt))) / SR;
      a[i] = p.level * 2 * Math.max(0, Math.sin(2 * Math.PI * 4 * tt)) * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
    }
    chunks.push(a); t += sec;
  }
  const all = new Float32Array(chunks.reduce((k, c) => k + c.length, 0));
  let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const index = new Map<number, number[]>();
  all.forEach((v, i) => { if (v !== 0) { const l = index.get(v) ?? []; l.push(i); index.set(v, l); } });
  /** Where in the fed audio a request's samples begin (every request is a copy of fed samples). */
  const locate = (pcm: Float32Array): number | undefined => {
    const j = pcm.findIndex((v) => v !== 0);
    if (j < 0) return undefined;
    for (const pos of index.get(pcm[j]) ?? []) {
      const off = pos - j;
      let ok = off >= 0;
      for (let k = j; ok && k < Math.min(pcm.length, j + 64); k++) ok = pcm[k] === all[off + k];
      if (ok) return off;
    }
    return undefined;
  };
  return { all, words, locate };
}

type Opts = { parts: Part[]; reconfirmSec: number; pipelineDrafts?: boolean; holdReconfirmsUntilQuietAnswered?: boolean;
  holdQuietUntilFed?: boolean; maxBufferDuration?: number; emptyFirstQuiet?: boolean; quietVoice?: boolean };
async function run(o: Opts) {
  const { all, words, locate } = compose(o.parts);
  const rows = new Map<string, { text: string; start: number; end: number; completed: boolean }>();
  const reconfirmHeard = new Set<string>(), quietAnswered = new Set<string>();
  /** Words of rows published as final without a draft first: with the second pass on, only a quiet voice's. */
  const drafted = new Set<string>(), direct = new Set<string>();
  const quietCalls: { from: number; to: number }[] = [];
  let afterDraft = false, unmarkedQuietOnly = 0, heldReconfirms = 0, quietDone = false;
  let releaseReconfirms: () => void = () => {};
  const reconfirmsHeld = new Promise<void>((r) => { releaseReconfirms = r; });
  let fed = false;
  const heardIn = (pcm: Float32Array) => {
    const off = (locate(pcm) ?? 0) / SR, dur = pcm.length / SR;
    return words.filter((w) => Math.min(w.end, off + dur) - Math.max(w.start, off) >= 0.2)
      .map((w) => ({ text: w.word, start: Math.max(0, w.start - off), end: Math.min(dur, w.end - off), avg_logprob: -0.3 }));
  };
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _prompt, hint) => {
      const reconfirm = afterDraft && !hint?.quietVoiceOnly;
      let segments = heardIn(pcm);
      if (hint?.quietVoiceOnly) {
        const off = (locate(pcm) ?? 0) / SR;
        quietCalls.push({ from: off, to: off + pcm.length / SR });
        if (o.holdQuietUntilFed) while (!fed) await sleep(10);
        if (o.emptyFirstQuiet && quietCalls.length === 1) segments = [];
        segments.forEach((s) => quietAnswered.add(s.text));
        setTimeout(() => { quietDone = true; releaseReconfirms(); }, 50);
      } else if (segments.length && segments.every((s) => QUIET_WORDS.includes(s.text))) unmarkedQuietOnly++;
      if (reconfirm) {
        segments.forEach((s) => reconfirmHeard.add(s.text));
        if (o.holdReconfirmsUntilQuietAnswered && segments.some((s) => QUIET_WORDS.includes(s.text)) && !quietDone) { heldReconfirms++; await reconfirmsHeld; }
      }
      return { text: segments.map((s) => s.text).join(' '), language: 'hu', duration: pcm.length / SR, segments } as never;
    },
    sink: {
      segment(s) {
        if (!s.text.trim()) { rows.delete(s.segment_id); return; }
        rows.set(s.segment_id, { text: s.text, start: s.start, end: s.end, completed: true });
        if (!drafted.has(s.segment_id)) s.text.split(/\s+/).filter(Boolean).forEach((w) => direct.add(w));
      },
      draft(s) {
        if (!s.text.trim()) { rows.delete(s.segment_id); return; }
        drafted.add(s.segment_id);
        rows.set(s.segment_id, { text: s.text, start: s.start, end: s.end, completed: false });
        afterDraft = true; queueMicrotask(() => { afterDraft = false; });
      },
      finalize() {},
    },
    coverageLogIntervalMs: 0, reconfirmSec: o.reconfirmSec,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, idleTimeoutSec: 0.5, maxBufferDuration: o.maxBufferDuration ?? 30,
      quietVoice: o.quietVoice ?? true, ...(o.pipelineDrafts ? { pipelineDrafts: true, maxInFlightPerSpeaker: 3 } : {}) },
  });
  const t0 = 1_800_000_000_000;
  let pos = 0, partEnd = 0, skew = 0;
  for (const p of o.parts) {
    partEnd += Math.round(p.words.length * (p.wordSec ?? 0.5) * SR);
    for (; pos < partEnd; pos += FRAME) {
      const frame = all.slice(pos, Math.min(pos + FRAME, partEnd));
      pipe.feedAudio(0, 'Anna', frame, t0 + (pos / SR) * 1000 + skew);
      if (p.gapMs && (pos / FRAME) % 4 === 3) skew += p.gapMs;
      if (frame.length < FRAME) pos = partEnd - FRAME;
      await sleep(20);
    }
    if (p.pauseAfterMs) await sleep(p.pauseAfterMs);   // capture time runs on: one turn
  }
  fed = true;
  await sleep(1500);
  await pipe.dispose();
  const done = [...rows.values()].filter((r) => r.completed).sort((a, b) => a.start - b.start)
    .map((r) => ({ text: r.text, start: +(r.start - t0 / 1000).toFixed(2), end: +(r.end - t0 / 1000).toFixed(2) }));
  const said = done.flatMap((r) => r.text.split(/\s+/).filter(Boolean));
  const times = (w: string) => said.filter((x) => x === w).length;
  return { done, said, times, direct, draftsLeft: [...rows.values()].filter((r) => !r.completed).length, reconfirmHeard, quietAnswered,
    quietCalls, unmarkedQuietOnly, heldReconfirms, words };
}
type Run = Awaited<ReturnType<typeof run>>;
const both = (a: Set<string>, b: Set<string>) => [...a].filter((w) => b.has(w));
/** No word published in a quiet voice's row is published again by any other row. */
const quietOnce = (r: Run) => [...r.direct].every((w) => r.times(w) === 1);
/** Every word the quiet final answered a second or more past its window's start is published: only
 *  the edge a reconfirmation may already have heard can be left out. */
const keptPastEdge = (r: Run) => r.words.filter((w) => r.quietAnswered.has(w.word) && w.start >= (r.quietCalls[0]?.from ?? 0) + 1)
  .every((w) => r.times(w.word) === 1);
/** The loud words were reconfirmed as one group (one row), and that row holds no word of a quiet row. */
const loudReconfirmed = (r: Run) => r.done.some((x) => LOUD_WORDS.every((w) => x.text.split(' ').includes(w)) && !x.text.split(' ').some((w) => r.direct.has(w)));
const loudAll = (r: Run) => LOUD_WORDS.every((w) => r.times(w) >= 1) && r.draftsLeft === 0;

// A quiet voice alone: one final request, never a draft, never reconfirmed.
{
  const r = await run({ parts: [{ level: QUIET, words: QUIET_WORDS.slice(0, 6) }], reconfirmSec: 10 });
  check('a quiet voice alone goes out once, as its final, and is not sent again', r.quietCalls.length === 1 && r.unmarkedQuietOnly === 0, JSON.stringify(r.quietCalls));
  check('… and every word of it is published once', QUIET_WORDS.slice(0, 6).every((w) => r.times(w) === 1) && r.draftsLeft === 0, JSON.stringify(r.done));
}
// Loud then quiet in one turn, the second pass on every word: each frame's reconfirmation is answered
// before the quiet final, and the last one's padding reaches into the quiet speech.
{
  const r = await run({ parts: [{ level: LOUD, words: LOUD_WORDS }, { level: QUIET, words: QUIET_WORDS }], reconfirmSec: 0.5 });
  const shared = both(r.reconfirmHeard, r.quietAnswered);
  check('reconfirmed first: a reconfirmation heard words the quiet final also answered', shared.length > 0, JSON.stringify({ heard: [...r.reconfirmHeard], quiet: [...r.quietAnswered] }));
  check('reconfirmed first: no word of the quiet final is published twice', quietOnce(r), JSON.stringify(r.done));
  check('reconfirmed first: only its edge may be left out, and every loud word is published', keptPastEdge(r) && loudAll(r), JSON.stringify(r.done));
}
// The same, with each reconfirmation that heard quiet speech answered only after the quiet final.
{
  const r = await run({ parts: [{ level: LOUD, words: LOUD_WORDS }, { level: QUIET, words: QUIET_WORDS }], reconfirmSec: 0.5, holdReconfirmsUntilQuietAnswered: true });
  const shared = both(r.reconfirmHeard, r.quietAnswered);
  check('quiet first: a reconfirmation that heard the quiet final\'s words answered after it', r.heldReconfirms > 0 && shared.length > 0, JSON.stringify({ held: r.heldReconfirms, shared }));
  check('quiet first: no word of the quiet final is published twice', quietOnce(r), JSON.stringify(r.done));
  check('quiet first: every word the quiet final answered is published, and every loud word', [...r.quietAnswered].every((w) => r.times(w) === 1) && loudAll(r), JSON.stringify(r.done));
}
// Loud then quiet, groups of 10 s: the open group is closed by the quiet text and stops at its first sample.
{
  const r = await run({ parts: [{ level: LOUD, words: LOUD_WORDS }, { level: QUIET, words: QUIET_WORDS }], reconfirmSec: 10 });
  check('a group closed by a quiet text is reconfirmed without hearing it', r.direct.size > 0 && loudReconfirmed(r), JSON.stringify(r.done));
  check('… and every word is published once', [...LOUD_WORDS, ...QUIET_WORDS].every((w) => r.times(w) === 1) && r.draftsLeft === 0, JSON.stringify(r.done));
}
// Quiet then loud in one turn: the quiet final is published first; the loud group's padding stops at its end.
{
  const r = await run({ parts: [{ level: QUIET, words: QUIET_WORDS.slice(0, 4), pauseAfterMs: 1200 }, { level: LOUD, words: LOUD_WORDS }], reconfirmSec: 10 });
  check('a group after a quiet text is reconfirmed without hearing it', r.direct.size > 0 && loudReconfirmed(r), JSON.stringify(r.done));
  check('… and every word is published once', [...QUIET_WORDS.slice(0, 4), ...LOUD_WORDS].every((w) => r.times(w) === 1) && r.draftsLeft === 0, JSON.stringify(r.done));
  const r2 = await run({ parts: [{ level: QUIET, words: QUIET_WORDS.slice(0, 4), pauseAfterMs: 1200 }, { level: LOUD, words: LOUD_WORDS }], reconfirmSec: 0.5 });
  check('… also with the second pass on every word', r2.quietAnswered.size > 0 && quietOnce(r2) && [...r2.quietAnswered].every((w) => r2.times(w) === 1) && loudAll(r2), JSON.stringify(r2.done));
}
// Loud speech follows while the quiet final is still on its way, drafts pipelined beside it.
{
  const r = await run({ parts: [{ level: QUIET, words: QUIET_WORDS.slice(0, 4), pauseAfterMs: 700 }, { level: LOUD, words: LOUD_WORDS }],
    reconfirmSec: 0.5, pipelineDrafts: true, holdQuietUntilFed: true });
  check('a quiet final overtaken by later speech: no word of a quiet row is published again, every word is published', quietOnce(r)
    && QUIET_WORDS.slice(0, 4).every((w) => r.times(w) >= 1) && loudAll(r), JSON.stringify({ direct: [...r.direct], done: r.done }));
}
// Frames lost inside one turn: capture time runs ahead of the audio by the gaps. A quiet voice cut at
// the hard cap, then loud speech; the loud group's second pass must stop where the quiet text ends.
for (const [gapMs, reconfirmSec] of [[350, 10], [350, 3], [450, 3]] as const) {
  const parts = [{ level: QUIET, words: QUIET_WORDS.slice(0, 5), wordSec: 1, gapMs }, { level: QUIET, words: QUIET_WORDS.slice(5, 6) },
    { level: LOUD, words: LOUD_WORDS }];
  const r = await run({ parts, reconfirmSec, maxBufferDuration: 5 });
  // Groups of 3 s share their padding with each other: only the quiet rows are this change's to check there.
  const once = reconfirmSec >= 10 ? [...new Set(r.said)].every((w) => r.times(w) === 1) : quietOnce(r);
  check(`capture gaps of ${gapMs} ms, second pass ${reconfirmSec} s: no word of a quiet row is published again${reconfirmSec >= 10 ? ', no word twice' : ''}, every loud word is published`,
    once && loudAll(r) && r.direct.size > 0, JSON.stringify(r.done));
}
// The same audio with the quiet path off (its default): the loud group's second pass hears its own
// audio, so its last words are not lost.
{
  const parts = [{ level: QUIET, words: QUIET_WORDS.slice(0, 5), wordSec: 1, gapMs: 350 }, { level: QUIET, words: QUIET_WORDS.slice(5, 6) },
    { level: LOUD, words: LOUD_WORDS }];
  const r = await run({ parts, reconfirmSec: 10, maxBufferDuration: 5, quietVoice: false });
  check('capture gaps, quiet path off: every loud word is published once after the second pass',
    LOUD_WORDS.every((w) => r.times(w) === 1) && r.draftsLeft === 0 && loudReconfirmed(r), JSON.stringify(r.done));
}
// A long quiet voice is cut at the hard cap: each request carries only audio no earlier one carried, and an
// empty answer publishes nothing for its own audio, leaving what follows it to the next window.
{
  const r = await run({ parts: [{ level: QUIET, words: QUIET_WORDS, wordSec: 1 }], reconfirmSec: 10, maxBufferDuration: 5, emptyFirstQuiet: true });
  const sent = r.quietCalls.map((c) => [+c.from.toFixed(2), +c.to.toFixed(2)]);
  check('a capped quiet voice is sent in windows that do not overlap', r.quietCalls.length >= 2 && r.quietCalls.every((c, i) => !i || c.from >= r.quietCalls[i - 1].to - 0.001), JSON.stringify(sent));
  const [a, b] = r.quietCalls;
  const before = r.words.filter((w) => a && w.end <= a.to).map((w) => w.word);
  const next = r.words.filter((w) => a && b && w.start >= a.to && w.end <= b.to).map((w) => w.word);
  check('the empty first answer published nothing for its own audio', before.length > 0 && before.every((w) => r.times(w) === 0), JSON.stringify({ sent, done: r.done }));
  check('the words of the next window, after its cut, are published once', next.length > 0 && next.every((w) => r.times(w) === 1), JSON.stringify({ sent, done: r.done }));
  check('published quiet rows do not overlap in time', r.done.every((x, i) => !i || x.start >= r.done[i - 1].end - 0.01), JSON.stringify(r.done));
}

if (failed) { console.error(`\n❌ quiet-final: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ quiet-final: a quiet voice is published from its own final answer, once, never inside the second pass');
