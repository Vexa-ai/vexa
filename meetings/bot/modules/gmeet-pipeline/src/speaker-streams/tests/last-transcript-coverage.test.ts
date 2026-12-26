/**
 * A window that closes with no better text than its last transcript claims only the audio that transcript heard:
 * its text ends there, and speech after it is recorded as missing, so no words go without a trace.
 *
 *   tsx src/speaker-streams/tests/last-transcript-coverage.test.ts
 */
import { SpeakerStreamManager } from '../manager.js';
import { setLogger } from '../../log.js';

let checks = 0;
function ok(cond: boolean, msg: string): void {
  if (!cond) throw new Error(`assertion failed: ${msg}`);
  console.log(`  ✅ ${msg}`);
  checks++;
}
setLogger(() => {});

const SR = 16000, FRAME = 4096, SEC = SR / FRAME;                     // frames per second of audio
const T0 = 1_800_000_000_000, SID = 'ch-1:1', DRAFT = 'the first words';
/** Voiced syllables, four a second, on a gliding pitch with overtones. */
let phase = 0;
const speech = (n: number) => {
  const t = n / SR, syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
  phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
  return 0.1 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
};
const silence = () => 0;

function harness(config: ConstructorParameters<typeof SpeakerStreamManager>[0] = {}) {
  const mgr = new SpeakerStreamManager(config);
  const texts: { text: string; start: number; end: number }[] = [];
  let requests = 0, n = 0;
  mgr.onSegmentReady = () => { requests++; };
  mgr.onSegmentPending = () => {};
  mgr.onSegmentConfirmed = (_id, _name, text, startMs, endMs) => { texts.push({ text, start: startMs - T0, end: endMs - T0 }); };
  mgr.addSpeaker(SID, 'Speaker');
  return {
    mgr, texts,
    requests: () => requests,
    feed: (sec: number, signal: (n: number) => number) => {
      for (let k = 0; k < Math.round(sec * SEC); k++) {
        mgr.feedAudio(SID, Float32Array.from({ length: FRAME }, () => signal(n++)), T0 + ((n - FRAME) / SR) * 1000);
      }
    },
    submit: () => (mgr as unknown as { trySubmit(id: string): Promise<void> }).trySubmit(SID),
    answer: (text: string, end = 0) => mgr.handleTranscriptionResult(SID, text, end, text ? [{ start: 0, end, text }] : [], 'en'),
    missing: () => mgr.missingRanges().map((m) => ({ ...m, startMs: m.startMs - T0, endMs: m.endMs - T0 })),
  };
}
const near = (a: number, b: number) => Math.abs(a - b) <= 700;

for (const [name, config] of [['a gapless feed', {}], ['a feed stamped at its callbacks', { callbackStampedFrames: true }]] as const) {
  // ── the lane closes while speech after the last transcript waits for an answer
  {
    const h = harness(config);
    h.feed(3, speech); await h.submit(); h.answer(DRAFT, 3);
    h.feed(5, speech); await h.submit();
    h.mgr.removeAll();
    ok(h.texts.length === 1 && h.texts[0].text === DRAFT && near(h.texts[0].end, 3000),
      `${name}: a removed lane publishes its last transcript for the 3 s it heard (${JSON.stringify(h.texts)})`);
    const [m] = h.missing();
    ok(!!m && near(m.startMs, 3000) && near(m.endMs, 8000), `${name}: the 5 s after it are recorded as missing (${JSON.stringify(h.missing())})`);
    ok(h.mgr.coverage().droppedSec > 4, `${name}: and counted as dropped, not transcribed`);
  }
  // ── silence after the last transcript is no loss
  {
    const h = harness(config);
    h.feed(3, speech); await h.submit(); h.answer(DRAFT, 3);
    h.feed(5, silence);
    h.mgr.removeAll();
    ok(h.texts.length === 1 && h.missing().length === 0, `${name}: silence after the last transcript is not a loss`);
  }
  // ── the final answer is empty: the draft stands for what it heard
  {
    const h = harness(config);
    h.feed(3, speech); await h.submit(); h.answer(DRAFT, 3);
    h.feed(5, speech);
    await h.mgr.flushSpeaker(SID, true);
    ok(h.requests() === 2, `${name}: the close asks for the whole window`);
    h.answer('');
    ok(h.texts.length === 1 && h.texts[0].text === DRAFT && near(h.texts[0].end, 3000), `${name}: an empty final keeps the draft`);
    const [m] = h.missing();
    ok(!!m && near(m.startMs, 3000) && near(m.endMs, 8000), `${name}: the voice after the draft is recorded as missing (${JSON.stringify(h.missing())})`);
    const c = h.mgr.coverage();
    ok(Math.abs(c.transcribedSec - 3) < 0.5 && Math.abs(c.noSpeechSec - 5) < 0.5, `${name}: and only the first 3 s count as transcribed (${c.transcribedSec} / ${c.noSpeechSec})`);
    h.mgr.removeAll();
  }
  // ── the window reaches the hard cap and its request is answered empty
  {
    const h = harness(config);
    h.feed(20, speech); await h.submit(); h.answer(DRAFT, 20);
    h.feed(11, speech); await h.submit();
    ok(h.requests() === 2, `${name}: the cap asks for the window`);
    h.answer('');
    ok(h.texts.length === 1 && h.texts[0].text === DRAFT && near(h.texts[0].end, 20_000), `${name}: an empty answer at the cap keeps the draft`);
    const [m] = h.missing();
    ok(!!m && near(m.startMs, 20_000) && m.endMs > 25_000, `${name}: the voice between the draft and the cut is recorded as missing (${JSON.stringify(h.missing())})`);
    h.mgr.removeAll();
  }
  // ── the draft covers the whole window: nothing is missing
  {
    const h = harness(config);
    h.feed(3, speech); await h.submit(); h.answer(DRAFT, 3);
    h.mgr.removeAll();
    ok(h.texts.length === 1 && h.missing().length === 0 && h.mgr.coverage().droppedSec === 0, `${name}: a transcript that heard everything leaves nothing missing`);
  }
}

console.log(`\n${checks} checks passed`);
process.exit(0);
