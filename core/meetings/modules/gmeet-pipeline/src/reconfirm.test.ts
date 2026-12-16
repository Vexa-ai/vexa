/**
 * Show fast, then reconfirm (#1783): with reconfirmation on, every confirmed window goes out at once
 * as a DRAFT (completed:false); when the speaker pauses (or ~10 s accumulate) the group's audio is
 * transcribed again with context and ONE confirmed segment replaces the drafts — under the first
 * draft's id, the other draft ids withdrawn. Under STT back-pressure the reconfirmation waits; if it
 * cannot happen the drafts are confirmed as they are (never lost).
 *   npx tsx src/reconfirm.test.ts
 */
import { createGmeetPipeline } from './gmeet-pipeline.js';
import { setLogger } from './log.js';
import type { TranscriptSegment } from './contracts/transcript-v1.js';

setLogger(() => {});
let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const SR = 16000, FRAME = 1024;
const LOW = { pauseFinalMs: 500, idleTimeoutSec: 1, submitInterval: 1, maxBufferDuration: 10, confirmThreshold: 1, pipelineDrafts: true, minAudioDuration: 0.75 };
const FULL = 'AT&T Bell Labs and IBM Watson Labs.';
const FRAGS = ['AT&T Bell…', '…and IBM…', '…Watson…', 'Labs.'];

function speech(n: number): Float32Array { const a = new Float32Array(n); for (let i = 0; i < n; i++) a[i] = 0.1 * Math.sin(i * 0.07) * (1 + 0.3 * Math.sin(i * 0.003)); return a; }

async function run(opts: { pressure?: { backingOff(): boolean }; failReconfirm?: boolean; noise?: number }) {
  const state = new Map<string, { text: string; completed: boolean }>();
  let firstDraftAt: number | undefined; const t0 = Date.now();
  const sink = {
    segment(s: TranscriptSegment) { state.set(s.segment_id, { text: s.text, completed: true }); },
    draft(s: TranscriptSegment) {
      if (!s.text.trim()) { state.delete(s.segment_id); return; }
      if (firstDraftAt === undefined) firstDraftAt = Date.now() - t0;
      if (!state.get(s.segment_id)?.completed) state.set(s.segment_id, { text: s.text, completed: false });
    },
    finalize() {},
  };
  let calls = 0, longCalls = 0, frag = 0;
  const transcribe = async (pcm: Float32Array) => {
    calls++;
    await sleep(40);
    const sec = pcm.length / SR;
    if (sec >= 3) {                       // the reconfirmation: the whole group, with context
      longCalls++;
      if (opts.failReconfirm) throw new Error('stt refused');
      return { text: FULL, language: 'en', duration: sec, segments: [{ start: 0, end: sec, text: FULL }] } as never;
    }
    const t = FRAGS[Math.min(frag++, FRAGS.length - 1)];
    return { text: t, language: 'en', duration: sec, segments: [{ start: 0, end: sec, text: t }] } as never;
  };
  const lane = createGmeetPipeline({ transcribe, sink, config: LOW, reconfirmSec: 10, reconfirmIdleMs: 800, reconfirmHoldMs: 1500,
    sttPressure: opts.pressure as never, onsetGapMs: 5000 });
  const room = () => Float32Array.from({ length: FRAME }, () => (opts.noise ?? 0) * Math.sqrt(3) * (2 * Math.random() - 1));
  // ~4 s of speech in 4 bursts with 0.6 s pauses, fed in real time.
  let ts = Date.now();
  for (let b = 0; b < 4; b++) {
    for (let f = 0; f < Math.round(0.9 * SR / FRAME); f++) { lane.feedAudio(0, 'Alice', speech(FRAME), ts); ts += FRAME / SR * 1000; await sleep(FRAME / SR * 1000); }
    for (let f = 0; f < Math.round(0.6 * SR / FRAME); f++) { lane.feedAudio(0, 'Alice', room(), ts); ts += FRAME / SR * 1000; await sleep(FRAME / SR * 1000); }
  }
  // The pause: reconfirmation runs. With `noise`, the open microphone keeps sending room noise.
  const pauseEnd = Date.now() + 4000;
  while (opts.noise && Date.now() < pauseEnd) {
    lane.feedAudio(0, 'Alice', room(), ts);
    ts += FRAME / SR * 1000; await sleep(FRAME / SR * 1000);
  }
  await sleep(Math.max(0, pauseEnd - Date.now()));
  const before = new Map(state);
  await lane.dispose();
  return { state, before, firstDraftAt, calls, longCalls };
}

{
  const r = await run({});
  check('a draft is shown fast (≤ 2.5 s after speech starts)', r.firstDraftAt !== undefined && r.firstDraftAt <= 2500, String(r.firstDraftAt));
  const rows = [...r.before.values()];
  check('after the pause the drafts are replaced by ONE confirmed segment with the reconfirmed text',
    rows.length === 1 && rows[0].completed && rows[0].text === FULL, JSON.stringify(rows));
  check('no "…" draft fragment persists', ![...r.state.values()].some((s) => s.text.includes('…')), JSON.stringify([...r.state.values()]));
  check('the reconfirmation is one STT call over the group', r.longCalls === 1, `long=${r.longCalls} calls=${r.calls}`);
}
{
  let backing = true;
  const r = await run({ pressure: { backingOff: () => backing } });
  const rows = [...r.before.values()];
  check('under back-pressure the reconfirmation waits, then promotes the drafts (nothing lost, no extra request)',
    r.longCalls === 0 && rows.length >= 2 && rows.every((s) => s.completed) && rows.map((s) => s.text).join(' ').includes('Labs.'), JSON.stringify(rows));
  backing = false;
}
{
  const r = await run({ failReconfirm: true });
  const rows = [...r.state.values()];
  check('a failed reconfirmation confirms the drafts as they are (never dropped)',
    rows.length >= 2 && rows.every((s) => s.completed) && rows.some((s) => s.text === 'Labs.'), JSON.stringify(rows));
}
for (const noise of [0.0015, 0.004]) {
  const r = await run({ noise });
  const first = [...r.before.values()].find((s) => s.text === FULL);
  check(`room noise (RMS ${noise}) after the speech does not hold the confirmed segment back`, first?.completed === true, JSON.stringify([...r.before.values()]));
}
// The last one: the loud phrase after the quiet one goes on for 12 s without a pause, through which the
// speaker's noise floor creeps up past the quiet phrase.
for (const [pause, lastLoud] of [[1.5, 2], [1.5, 12]]) {
  const name = `(then ${lastLoud} s loud)`;
  // Loud, quiet, loud in a noisy room: the quiet phrase (about 10 dB over the noise) is under the speech
  // gate's bar, so it is never sent alone. Its words must still reach a final, once.
  const finals = new Map<string, string>(), starts = new Map<string, number>(), drafts = new Set<string>(); let answers = 0;
  const level = (pcm: Float32Array, i: number) => { let s = 0; for (let k = i; k < i + 512; k++) s += pcm[k] * pcm[k]; return Math.sqrt(s / 512); };
  const transcribe = async (pcm: Float32Array) => {
    await sleep(40);
    let quiet = 0;
    for (let i = 0; i + 512 <= pcm.length; i += 512) { const l = level(pcm, i); if (l > 0.0045 && l < 0.012) quiet += 512; }
    const text = `Answer number ${++answers} with loud words${quiet >= SR ? ' and the quiet words' : ''}.`;   // never the same twice
    return { text, language: 'en', duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] } as never;
  };
  const lane = createGmeetPipeline({ transcribe, config: LOW, reconfirmSec: 10, reconfirmIdleMs: 1500, reconfirmHoldMs: 1500, onsetGapMs: 60_000,
    sink: { segment(s: TranscriptSegment) { finals.set(s.segment_id, s.text); starts.set(s.text, s.start); drafts.delete(s.segment_id); },
      draft(s: TranscriptSegment) { if (s.text.trim()) drafts.add(s.segment_id); else drafts.delete(s.segment_id); }, finalize() {} } });
  let ts = Date.now();
  const play = async (sec: number, voice?: (n: number) => Float32Array) => {
    for (let f = 0; f < Math.round(sec * SR / FRAME); f++) {
      const a = voice ? voice(FRAME) : new Float32Array(FRAME);
      for (let i = 0; i < FRAME; i++) a[i] += 0.002 * Math.sqrt(3) * (2 * Math.random() - 1);
      lane.feedAudio(0, 'Alice', a, ts); ts += FRAME / SR * 1000; await sleep(FRAME / SR * 1000);
    }
  };
  await play(1); await play(2, speech); await play(4);
  const early = finals.size;
  const quietFrom = ts / 1000;
  await play(2, (n) => speech(n).map((x) => x * 0.085)); await play(pause); await play(lastLoud, speech); await play(4);
  const before = [...finals.values()], left = [...drafts];
  await lane.dispose();
  check(`a loud phrase is confirmed during the noisy pause after it ${name}`, early === 1, String(early));
  check(`a quiet phrase between two loud ones reaches a final, once ${name}`, before.filter((t) => t.includes('quiet words')).length === 1, JSON.stringify(before));
  const start = starts.get(before.find((t) => t.includes('quiet words')) ?? '') ?? NaN;
  check(`and that final starts where the quiet phrase does ${name}`, Math.abs(start - quietFrom) <= 0.3, `${(start - quietFrom).toFixed(2)} s off`);
  check(`no draft is left beside it ${name}`, left.length === 0, JSON.stringify(left));
}
if (failed) { console.error(`\n❌ reconfirm: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('✅ reconfirm: drafts show fast, one reconfirmed segment replaces them, back-pressure and faults never lose words');
