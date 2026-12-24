/**
 * A second recognition that did not read all of its audio is read on; one that reads all of it, and only differs from
 * worse drafts, is used as it is.
 *
 * The audio is a row of numbers, each a run of one loudness, which a stand-in for the speech service reads back with
 * the time of each word, and answers after a fixed time.
 *   npx tsx src/pipeline/tests/read-on.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../gmeet-pipeline.js';
import { readOn } from '../read-on.js';
import { setLogger } from '../../log.js';
import type { TranscriptSegment } from '../../contracts/transcript-v1.js';
import type { TranscriptionResult, TranscriptionSegment } from '@vexa/transcribe-whisper';

let logs: string[] = [];
setLogger((m) => logs.push(m));
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const SR = 16_000, FRAME = 1600, WORD_SEC = 0.4, FIRST = 100;
const WORDS = ('he is right . i can send the full report after our meeting . it has every ticket in one place . '
  + 'hotels are already there under other costs').split(' ');
const speech = (words: string[]) => {
  const pcm = new Float32Array(Math.round(words.length * WORD_SEC * SR));
  words.forEach((w, i) => { if (w !== '.') pcm.fill((FIRST + WORDS.indexOf(w)) / 1000, i * WORD_SEC * SR, (i + 1) * WORD_SEC * SR); });
  return pcm;
};
/** What a service that hears everything answers. */
function hear(pcm: Float32Array): TranscriptionResult {
  const segments: TranscriptionSegment[] = [];
  let open: NonNullable<TranscriptionSegment['words']> = [];
  const close = () => {
    if (open.length) segments.push({ start: open[0].start, end: open[open.length - 1].end, text: open.map((w) => w.word).join(''), words: open });
    open = [];
  };
  for (let i = 0; i < pcm.length;) {
    const v = Math.round(pcm[i] * 1000), from = i;
    while (i < pcm.length && Math.round(pcm[i] * 1000) === v) i++;
    if (v >= FIRST) open.push({ word: ` ${WORDS[v - FIRST]}`, start: from / SR, end: i / SR, probability: 1 }); else close();
  }
  close();
  return { text: segments.map((s) => s.text.trim()).join(' '), language: 'en', duration: pcm.length / SR, segments };
}
const only = (r: TranscriptionResult, keep: (s: TranscriptionSegment, i: number) => boolean): TranscriptionResult => {
  const segments = r.segments.filter(keep);
  return { ...r, segments, text: segments.map((s) => s.text.trim()).join(' ') };
};
const said = WORDS.filter((w) => w !== '.').join(' ');

// ── the function by itself ──
{
  const pcm = speech(WORDS), all = hear(pcm), asked: number[] = [];
  const run = (answer: TranscriptionResult, shown = said, ask = async (p: Float32Array): Promise<TranscriptionResult | undefined> => hear(p), prompt?: string) => {
    asked.length = 0;
    return readOn(pcm, answer, shown, 4, prompt, async (p) => { asked.push(p.length / SR); return ask(p); });
  };
  const stopped = await run(only(all, (_, i) => i === 0));
  check('an answer that stops after the first sentence is read on from there', stopped.text === said && !stopped.lost && asked.length === 1, JSON.stringify({ stopped, asked }));
  const skipped = await run(only(all, (_, i) => i !== 1));
  check('a sentence skipped in the middle is read and put in its place', skipped.text === said && !skipped.lost && asked.length === 1 && asked[0] < 5, JSON.stringify({ skipped, asked }));
  const steps = await run(only(all, (_, i) => i === 0), said, async (p) => only(hear(p), (_, i) => i === 0));
  check('a service that stops after every sentence is read on after each', steps.text === said && !steps.lost && asked.length === 3, JSON.stringify({ steps, asked }));
  const never = await run(only(all, (_, i) => i === 0), said, async () => undefined);
  check('what nobody reads is reported as lost, after one request', !!never.lost && asked.length === 1, JSON.stringify({ never, asked }));
  const muddled = await run(all, 'he is right i cannot sender fool. Take a look at what it is about, a full report after meat. ' + said);
  check('worse drafts are no loss: the answer has a word everywhere, and nothing is asked', muddled.text === said && !muddled.lost && asked.length === 0, JSON.stringify({ muddled, asked }));
  const stretched = only(all, (_, i) => i === 0);
  const last = stretched.segments[0].words![2];
  stretched.segments = [{ ...stretched.segments[0], end: pcm.length / SR, words: [...stretched.segments[0].words!.slice(0, 2), { ...last, end: pcm.length / SR }] }];
  const long = await run(stretched);
  check('a last word stretched over the unread rest hides nothing', !long.lost && long.text.includes('hotels are already there') && asked.length === 1, JSON.stringify({ long, asked }));
  const words = 'please copy me on the final numbers';
  const echo: TranscriptionResult = { ...all, text: words, segments: [{ start: 0, end: pcm.length / SR, text: words,
    words: words.split(' ').map((w, i) => ({ word: ` ${w}`, start: i * 1.5, end: i * 1.5 + 1, probability: 1 })) }] };
  const repeated = await run(echo, said, undefined, `Wait. ${words}`);
  check('the earlier text said again is no reading: the audio is asked again', repeated.text === said && asked.length === 1, JSON.stringify({ repeated, asked }));
  const untimed: TranscriptionResult = { ...all, text: 'he is right', segments: [{ start: 0, end: pcm.length / SR, text: 'he is right' }] };
  check('without the times of words a loss stays a loss', !!(await run(untimed)).lost && asked.length === 0);
}

// ── the lane, at the speeds a service answers in ──
for (const answerMs of [700, 1000, 1500, 2200, 3000]) {
  logs = [];
  const rows = new Map<string, TranscriptSegment>();
  let requests = 0;
  const lane = createGmeetPipeline({
    transcribe: async (pcm) => {
      requests++;
      await sleep(answerMs);
      const sec = pcm.length / SR, r = hear(pcm);
      return sec > 5 ? only(r, (_, i) => i === 0) : r;      // long audio: it stops after the first sentence
    },
    sink: { segment: (s) => { rows.set(s.segment_id, s); }, draft: (s) => { if (s.text) rows.set(s.segment_id, s); else rows.delete(s.segment_id); }, finalize: () => {} },
    reconfirmSec: 10, coverageLogIntervalMs: 0,
    config: { pauseFinalMs: 500, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1, pipelineDrafts: true, minAudioDuration: 0.75 },
  });
  const pcm = speech(WORDS);
  for (let o = 0; o < pcm.length; o += FRAME) { lane.feedAudio(0, 'Ann', pcm.subarray(o, o + FRAME), Date.now()); await sleep(100); }
  await sleep(20_000);
  await lane.dispose();
  const shown = [...rows.values()].sort((a, b) => a.start - b.start);
  // A window's cut can halve a word, which this service then hears on both sides.
  const text = shown.map((s) => s.text).join(' ').replace(/\b(\w+) \1\b/g, '$1');
  const summary = logs.find((l) => l.includes('[RECONFIRM] ')) ?? '';
  check(`answers after ${answerMs} ms: every sentence is there`, shown.every((s) => s.completed) && ['he is right', 'send the full report after', 'every ticket in one', 'already there under other costs'].every((w) => text.includes(w)), text);
  check(`answers after ${answerMs} ms: … from the second recognition, read on`, /read-on=[1-6] /.test(summary) && summary.includes('confirmed-as-drafted=0'), `${summary} (${requests} requests)`);
}

if (failed) { console.error(`\n❌ read-on: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ read-on: what a second recognition did not read is read, and drafts are kept only when nobody reads it');
