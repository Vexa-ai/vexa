/**
 * Two neighbouring groups of one speaker: the second recognition of each hears its own drafts' audio, and
 * the padding around it only where no other group is, so a word at their shared edge is written once.
 * Through the lane's published output, with an STT that hears a word when more than half of it is inside
 * the audio sent.
 *   npx tsx src/pipeline/tests/reconfirm-edges.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../../index.js';
import { setLogger } from '../../log.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail: unknown = '') => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${JSON.stringify(detail)}`}`);
  if (!cond) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const SR = 16000, FRAME = 4096, WORD = 0.4 * SR;

/** Word k is every sample of the k-th 0.4 s, marked by the size of its samples. */
const audioOf = (words: number) => Float32Array.from({ length: words * WORD }, (_, i) => (i % 2 ? 1 : -1) * (100 + Math.floor(i / WORD)) / 1000);
const wordAt = (v: number) => Math.round(Math.abs(v) * 1000) - 100;

interface Opts { words: number; reconfirmSec: number; pauseAtWord?: number; stamped?: boolean; failSecondPass?: (n: number) => boolean }
async function run(o: Opts) {
  const all = audioOf(o.words);
  const rows = new Map<string, { text: string; start: number; completed: boolean }>();
  const secondPass: number[][] = [];
  let afterDraft = false;
  const lane = createGmeetPipeline({
    transcribe: async (pcm) => {
      const samples = new Map<number, number[]>();
      pcm.forEach((v, i) => { const w = wordAt(v); samples.set(w, [...(samples.get(w) ?? []).slice(0, 1), i]); });
      const segments = [...samples].filter(([, [a, b]]) => (b ?? a) - a + 1 > WORD / 2)
        .map(([w, [a, b]]) => ({ text: `word${w}`, start: a / SR, end: (b + 1) / SR }));
      if (afterDraft) {
        secondPass.push([...samples.keys()]);
        if (o.failSecondPass?.(secondPass.length)) { await sleep(30); throw new Error('stt refused'); }
      }
      await sleep(30);
      return { text: segments.map((s) => s.text).join(' '), language: 'en', duration: pcm.length / SR, segments } as never;
    },
    sink: {
      segment(s) { rows.set(s.segment_id, { text: s.text, start: s.start, completed: true }); },
      draft(s) {
        if (!s.text.trim()) { rows.delete(s.segment_id); return; }
        rows.set(s.segment_id, { text: s.text, start: s.start, completed: false });
        afterDraft = true; queueMicrotask(() => { afterDraft = false; });
      },
      finalize() {},
    },
    onError: () => {}, coverageLogIntervalMs: 0, reconfirmSec: o.reconfirmSec, reconfirmIdleMs: 600, onsetGapMs: 5000,
    config: { submitInterval: 0.2, minAudioDuration: 0.7, idleTimeoutSec: 0.3, confirmThreshold: 1, maxBufferDuration: 10, callbackStampedFrames: o.stamped },
  });
  let ts = 1_800_000_000_000;
  const pauseAt = o.pauseAtWord === undefined ? -1 : Math.floor(o.pauseAtWord * WORD / FRAME);
  for (let k = 0; k * FRAME < all.length; k++) {
    if (k === pauseAt) { await sleep(1500); ts += 1500; }
    lane.feedAudio(0, 'Anna', all.slice(k * FRAME, (k + 1) * FRAME), ts);
    ts += (FRAME / SR) * 1000;
    await sleep((FRAME / SR) * 1000);
  }
  await sleep(2000);
  await lane.dispose();
  const said = [...rows.values()].sort((a, b) => a.start - b.start).flatMap((r) => r.text.split(' '));
  return { said, secondPass, drafts: [...rows.values()].filter((r) => !r.completed).length };
}
const expected = (n: number) => Array.from({ length: n }, (_, k) => `word${k}`).join(' ');

for (const stamped of [false, true]) {
  const by = stamped ? 'stamped frames' : 'plain frames';
  for (const reconfirmSec of [1, 3]) {
    const r = await run({ words: 30, reconfirmSec, stamped });
    check(`${by}, groups of ${reconfirmSec} s without a pause: every word is written once, in order`,
      r.secondPass.length >= 2 && r.said.join(' ') === expected(30) && !r.drafts, { said: r.said, secondPass: r.secondPass });
  }
  const p = await run({ words: 20, reconfirmSec: 10, pauseAtWord: 9, stamped });
  check(`${by}, two groups with a pause between: every word is written once, in order`, p.said.join(' ') === expected(20) && !p.drafts, p.said);
  const f = await run({ words: 30, reconfirmSec: 3, stamped, failSecondPass: (n) => n % 2 === 1 });
  check(`${by}, every other group keeps its drafts: still every word once`, f.secondPass.length >= 2 && f.said.join(' ') === expected(30) && !f.drafts, f.said);
}

/** A voice: overtones over a pitch that moves. */
const voice = (sec: number) => { let at = 0; return Float32Array.from({ length: Math.round(sec * SR) }, (_, i) => {
  at += (2 * Math.PI * (140 + 25 * Math.sin((2 * Math.PI * 2 * i) / SR))) / SR;
  return 0.06 * (Math.sin(at) + 0.7 * Math.sin(2 * at) + 0.5 * Math.sin(3 * at)); }); };

// The answer to a turn's last window can be thrown away as invented text. Its audio then belongs to no draft.
{
  for (const [what, tail, heard] of [['a voice', voice(0.8), true], ['room noise', new Float32Array(0.8 * SR).map((_, i) => (i % 2 ? 1 : -1) * 0.001), false]] as const) {
    const sent: number[] = [], rows = new Map<string, { text: string; end: number }>();
    let drafted = 0, draftEnd = 0;
    const lane = createGmeetPipeline({
      transcribe: async (pcm) => {
        const sec = pcm.length / SR;
        await sleep(30);
        // The windows up to the first draft are read; the ones after it answer with invented text.
        const text = drafted && sec < 1.6 ? 'the plan for the plan for the plan for the plan for' : 'let us start with the plan';
        if (drafted && sec >= 1.6) sent.push(sec);
        return { text, language: 'en', duration: sec, segments: [{ text, start: 0, end: Math.min(sec, 1.9) }] } as never;
      },
      sink: { segment: (s) => { rows.set(s.segment_id, { text: s.text, end: s.end }); }, finalize() {},
        draft: (s) => { if (s.text.trim() && !drafted++) draftEnd = s.end; } },
      onError: () => {}, coverageLogIntervalMs: 0, reconfirmSec: 10, reconfirmIdleMs: 600, onsetGapMs: 5000,
      config: { submitInterval: 0.5, minAudioDuration: 0.7, idleTimeoutSec: 0.5, confirmThreshold: 1, maxBufferDuration: 10 },
    });
    const all = new Float32Array(2 * SR + tail.length); all.set(voice(2)); all.set(tail, 2 * SR);
    const t0 = 1_800_000_000_000;
    for (let o = 0; o < all.length; o += 1600) { lane.feedAudio(0, 'Anna', all.slice(o, o + 1600), t0 + o / 16); await sleep(100); }
    await sleep(3000);
    await lane.dispose();
    const last = Math.max(...[...rows.values()].map((r) => r.end)), spoken = t0 / 1000 + (heard ? 2.8 : 2);
    check(`${what} after the last draft, its own answer thrown away: the second recognition ${heard ? 'hears' : 'stops before'} it`,
      (heard ? sent[sent.length - 1] > 2.7 && Math.abs(last - spoken) < 0.15 : sent[sent.length - 1] < 2.7), { sent, draftEnd: draftEnd - t0 / 1000, last: last - t0 / 1000 });
  }
}

// A short reply after a pause closes the group before it. The end of that group's last word, past the time the
// service gave it, is not the reply's audio, so the group still hears it.
{
    const asked: { sec: number; quiet: boolean }[] = [];
  const lane = createGmeetPipeline({
    transcribe: async (pcm, _prompt, hint) => {
      const sec = pcm.length / SR, quiet = !!hint?.quietVoiceOnly;
      asked.push({ sec, quiet });
      await sleep(30);
      const text = quiet ? 'okay then' : sec < 1.6 ? 'the plan for the plan for the plan for the plan for' : 'let us start with the plan';
      return { text, language: 'en', duration: sec, segments: [{ text, start: 0, end: Math.min(sec, 1.7), avg_logprob: -0.2, no_speech_prob: 0.01 }] } as never;
    },
    sink: { segment() {}, draft() {}, finalize() {} },
    onError: () => {}, coverageLogIntervalMs: 0, reconfirmSec: 10, reconfirmIdleMs: 5000, onsetGapMs: 5000,
    config: { submitInterval: 1.8, minAudioDuration: 1, idleTimeoutSec: 0.5, pauseFinalMs: 300, minFinalAudioSec: 1, confirmThreshold: 1, maxBufferDuration: 10, quietVoice: true },
  });
  let ts = 1_800_000_000_000;
  for (const said of [voice(3), voice(0.6)]) {           // silence is not captured
    for (let o = 0; o < said.length; o += 1600) { lane.feedAudio(0, 'Anna', said.slice(o, o + 1600), ts); ts += 100; await sleep(100); }
    ts += 1500; await sleep(1500);
  }
  await sleep(3000);
  await lane.dispose();
  const at = asked.findIndex((x) => x.quiet), second = asked[at + 1];
  check('a short reply closes the group: the second recognition still hears the end of its last word', at > 0 && !!second && second.sec > 2.9 && second.sec < 3.4, asked);
}

if (failed) { console.error(`\n❌ reconfirm-edges: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ reconfirm-edges: neighbouring groups share no audio, so no word is written twice');
