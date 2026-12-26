/**
 * Quiet speech in short turns reaches transcription; noise at the same level does not, steady or with
 * pauses; and a lane that did not ask for it behaves as before.
 *
 * Every channel turn is its own stream, and the capture delivers no frames for a speaker's silence, so a
 * short turn may hold no quiet frame at all. The noise floor followed frame by frame then stays at its
 * assumed starting level, and speech below four times that level was skipped as "no speech": a meeting
 * with a quiet microphone ended with little or no text and no fault.
 *   npx tsx src/pipeline/tests/quiet-speech.test.ts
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
const SR = 16000, FRAME = 4096, CAPTURE_PEAK = 0.005;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let seed = 11;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
const white = () => (rnd() * 2 - 1) * Math.sqrt(3);
/** Voiced syllables, four a second, on a gliding pitch. */
const speech = (rms: number) => {
  let phase = 0;
  return (n: number): number => {
    const t = n / SR, syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return rms * 2 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  };
};
const noise = (rms: number) => (): number => white() * rms;
/** Noise in the first `on` samples of every frame, `rest` between. */
const pulses = (rms: number, on: number, rest: number) => (n: number): number => white() * (n % FRAME < on ? rms : rest);

/** One tone that glides from 100 Hz up, with no overtones. */
const glide = (rms: number) => (n: number): number => rms * Math.SQRT2 * Math.sin((2 * Math.PI * (100 + (15 * n) / SR) * n) / SR);
/** Two tones in turn, 0.4 s each with 0.6 s between. */
const beeps = (rms: number) => (n: number): number =>
  n % SR < 0.4 * SR ? rms * Math.SQRT2 * Math.sin((2 * Math.PI * (n % (2 * SR) < SR ? 440 : 350) * n) / SR) : 0;

/** A channel that is live for `talk` seconds and silent for `gap`, through the capture's own gate. */
async function sent(signal: (n: number) => number, talk: number, gap: number, quietVoice?: boolean) {
  let requests = 0;
  const pipe = createGmeetPipeline({
    transcribe: async (pcm) => { requests++; return { text: 'jó napot kívánok', language: 'hu', duration: pcm.length / SR, segments: [] }; },
    sink: { segment() {}, draft() {}, finalize() {} },
    coverageLogIntervalMs: 0, config: { submitInterval: 0.05, quietVoice },
  });
  const on = Math.round((talk * SR) / FRAME), off = Math.round((gap * SR) / FRAME);
  let ts = 1_800_000_000_000;
  for (let n = 0; n < 12 * (on + off); n++) {
    ts += (FRAME / SR) * 1000;
    if (n % (on + off) >= on) continue;
    const f = new Float32Array(FRAME);
    for (let k = 0; k < FRAME; k++) f[k] = signal(n * FRAME + k);
    if (f.some((v) => Math.abs(v) > CAPTURE_PEAK)) pipe.feedAudio(0, 'Anna', f, ts);
    if (n % 6 === 0) await sleep(5);
  }
  await pipe.dispose();
  const c = pipe.coverage();
  return { share: c.submittedSec / Math.max(1, c.capturedSec), requests };
}

for (const [talk, gap] of [[1.5, 1.5], [2, 2], [4, 3]]) {
  for (const level of [0.004, 0.006, 0.05]) {
    const s = await sent(speech(level), talk, gap, true);
    check(`speech at RMS ${level} in ${talk} s turns is sent (${Math.round(s.share * 100)}%)`, s.share >= 0.9, JSON.stringify(s));
  }
  for (const [name, signal] of [
    ['steady noise at RMS 0.004', noise(0.004)], ['steady noise at RMS 0.008', noise(0.008)],
    ['noise 64 ms in every 256 ms', pulses(0.006, 1024, 0.001)], ['noise 96 ms in every 256 ms, silence between', pulses(0.006, 1536, 0)],
  ] as const) {
    const s = await sent(signal, talk, gap, true);
    check(`${name}, ${talk} s stretches: nothing is sent`, s.requests === 0, JSON.stringify(s));
  }
  for (const [name, signal] of [['two tones in turn', beeps(0.005)], ['a gliding tone', glide(0.0037)]] as const) {
    const on = await sent(signal, talk, gap, true), off = await sent(signal, talk, gap);
    check(`${name}, ${talk} s stretches: no more is sent than without quietVoice`, on.share === off.share, JSON.stringify([on, off]));
  }
}
const before = await sent(speech(0.006), 2, 2);
check('without quietVoice the level gate alone decides, as before', before.requests === 0, JSON.stringify(before));

/** One 2 s turn through the lane, every request answered with `answer`: what is published, and the marks the requests carried. */
async function answered(rms: number, answer: (sec: number) => unknown) {
  const texts: string[] = [], marks: unknown[] = [];
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _prompt, hint) => { marks.push(hint?.quietVoiceOnly); return answer(pcm.length / SR) as never; },
    sink: { segment(s) { if (s.text.trim()) texts.push(s.text); }, draft() {}, finalize() {} },
    coverageLogIntervalMs: 0, config: { submitInterval: 0.05, quietVoice: true },
  });
  const voice = speech(rms);
  let ts = 1_800_000_000_000;
  for (let n = 0; n < Math.round((2 * SR) / FRAME); n++) {
    const f = new Float32Array(FRAME);
    for (let k = 0; k < FRAME; k++) f[k] = voice(n * FRAME + k);
    pipe.feedAudio(0, 'Anna', f, ts += (FRAME / SR) * 1000);
  }
  await pipe.dispose();
  return { texts, marks };
}
// A transcribe that drops the mark and passes every answer on as the STT sent it.
const TEXT = 'jó napot kívánok mindenkinek';
const BAD: [string, (sec: number) => unknown][] = [
  ['text alone', () => ({ text: TEXT, language: 'hu', duration: 2, segments: [] })],
  ['no score', (sec) => ({ text: TEXT, language: 'hu', duration: sec, segments: [{ text: TEXT, start: 0, end: sec }] })],
  ['a score under -1', (sec) => ({ text: TEXT, language: 'hu', duration: sec, segments: [{ text: TEXT, start: 0, end: sec, avg_logprob: -1.1 }] })],
  ['no end', (sec) => ({ text: TEXT, language: 'hu', duration: sec, segments: [{ text: TEXT, start: 0, avg_logprob: -0.2 }] })],
  ['no length', (sec) => ({ text: TEXT, language: 'hu', duration: sec, segments: [{ text: TEXT, start: 1, end: 1, avg_logprob: -0.2 }] })],
];
const good = await answered(0.006, (sec) => ({ text: TEXT, language: 'hu', duration: sec, segments: [{ text: TEXT, start: 0, end: sec, avg_logprob: -0.3 }] }));
check('a quiet turn goes out marked, and its text with times and a good score is published',
  good.marks.length > 0 && good.marks.every((m) => m === true) && good.texts.includes(TEXT), JSON.stringify(good));
for (const [name, answer] of BAD) {
  const quiet = await answered(0.006, answer), loud = await answered(0.05, answer);
  check(`even if transcribe ignores the mark, a quiet turn answered with ${name} publishes nothing`, quiet.texts.length === 0, JSON.stringify(quiet));
  check(`  …and the same answer over a normal voice goes out unmarked and is published as before`,
    loud.marks.every((m) => m === undefined) && loud.texts.includes(TEXT), JSON.stringify(loud));
}
if (failed) { console.error(`\n❌ quiet-speech: ${failed} checks FAILED.`); process.exit(1); }
console.log('\n✅ quiet-speech: quiet turns reach transcription, noise does not');
process.exit(0);
