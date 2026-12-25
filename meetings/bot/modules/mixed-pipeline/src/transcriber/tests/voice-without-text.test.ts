/**
 * On the mixed lane, a stretch in which a voice was heard and no text came of it is reported as a missing range
 * with a reason of its own: a closing window answered with no text, a closing window too quiet to be sent, and
 * quiet audio heard while no turn was open. Noise and a normal call report none, and no speaker is claimed. The
 * lane also says how loud the mix was. The last line prints a digest of everything published, to compare across
 * versions.
 *   npx tsx src/transcriber/tests/voice-without-text.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createHash } from 'node:crypto';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';
import { voicedSeconds } from '@vexa/transcribe-whisper';

const SR = 16000, FRAME = 4096;
const NO_TEXT = 'voice heard, no text kept', CUT = 'voice heard, its text cut as over silence';
const UNSENT = 'voice heard, too quiet to send';
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`);
  if (!cond) failed++;
};
let seed = 5;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
/** Voiced syllables, four a second, on a gliding pitch with overtones. */
const speech = (rms: number) => {
  let phase = 0;
  return (n: number): number => {
    const t = n / SR, syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return rms * 2 * syllable * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  };
};
const noise = (rms: number) => (): number => (rnd() * 2 - 1) * Math.sqrt(3) * rms;
const frameRms = (f: Float32Array) => Math.sqrt(f.reduce((n, v) => n + v * v, 0) / f.length);

type Answer = (sec: number) => Record<string, unknown>;
const TEXT = 'the database is the bottleneck';
const spoken: Answer = (sec) => ({ text: TEXT, language: 'en', language_probability: 0.99,
  segments: [{ text: TEXT, start: 0, end: Math.min(sec, 2.5), no_speech_prob: 0, avg_logprob: -0.1, compression_ratio: 1 }] });
const empty: Answer = () => ({ text: '', language: 'en', language_probability: 0.99, segments: [] });
const cutOverSilence: Answer = (sec) => ({ ...empty(sec), overSilence: [{ start: 0, end: sec }] });
const published: unknown[] = [];
const T0 = 1_760_000_000_000;

/** `signal` for `sec` seconds; inside a turn when `turn`, else with no turn open. */
async function call(signal: (n: number) => number, sec: number, answer: Answer, turn = true) {
  const confirmed: string[] = [];
  let emit!: (ev: BoundaryEvent) => void;
  const tc = await ChunkedTranscriber.create({
    language: 'en',
    transcribe: async (pcm: Float32Array) => answer(pcm.length / SR),
    publish: (_s: unknown, segs: { text: string; startMs?: number; endMs?: number }[]) => {
      for (const c of segs) { confirmed.push(c.text); published.push([c.text, c.startMs, c.endMs]); }
    },
    publishPending: () => {}, clearPending: () => {}, rename: () => {}, onError: () => {},
    makeSegmenter: (onBoundary: (ev: BoundaryEvent) => void) => { emit = onBoundary; return Promise.resolve<BoundarySource>({ appendFrame: async () => {}, reset() {} }); },
    log: () => {},
  } as any);
  const frames = Math.round((sec * SR) / FRAME);
  if (turn) emit({ kind: 'silence→speaker', tMs: T0, confidence: 0.9 });
  let loudest = 0;
  for (let n = 0; n < frames; n++) {
    const f = new Float32Array(FRAME);
    for (let k = 0; k < FRAME; k++) f[k] = signal(n * FRAME + k);
    loudest = Math.max(loudest, frameRms(f));
    tc.feedAudio(f, T0 + (n * FRAME / SR) * 1000);
  }
  if (turn) emit({ kind: 'speaker→silence', tMs: T0 + (frames * FRAME / SR) * 1000, confidence: 0.9 });
  await sleep(300);
  await tc.dispose();
  const levels = (tc as { audioLevels?: () => { activeSec: number; activeRmsP50: number; overSilenceSec: number } }).audioLevels?.()
    ?? { activeSec: 0, activeRmsP50: 0, overSilenceSec: -1 };
  return { confirmed, missing: tc.missingRanges(), levels, loudest };
}
const only = (missing: { reason: string }[], reason: string) => missing.length === 1 && missing[0].reason === reason;

{
  const r = await call(speech(0.05), 3, spoken);
  check('a normal call: its text is published and no stretch is reported', r.confirmed.length > 0 && r.missing.length === 0, JSON.stringify(r.missing));
  check('the level of the mix is counted', r.levels.activeSec >= 2 && r.levels.activeRmsP50 > 0.01, JSON.stringify(r.levels));
}
{
  const r = await call(speech(0.05), 3, empty);
  check('a closing window with a voice answered with no text is reported', only(r.missing, NO_TEXT), JSON.stringify(r.missing));
  check('… and no speaker is claimed for it', r.missing.every((m) => m.speakerName === 'Speaker'), JSON.stringify(r.missing));
}
{
  const r = await call(speech(0.05), 3, cutOverSilence);
  check('a closing window whose text was cut as over silence is reported with that reason', only(r.missing, CUT), JSON.stringify(r.missing));
  check('… and its seconds are counted', r.levels.overSilenceSec >= 2, JSON.stringify(r.levels));
}
{
  const r = await call(noise(0.05), 3, empty);
  check('noise answered with no text reports nothing', r.missing.length === 0, JSON.stringify(r.missing));
}
const QUIET = 0.008;
{
  const s = speech(QUIET), pcm = new Float32Array(3 * SR).map((_, n) => s(n));
  check('the quiet voice holds a second of voice', voicedSeconds(pcm, SR, 0.0025) >= 1, String(voicedSeconds(pcm, SR, 0.0025)));
}
{
  const r = await call(speech(QUIET), 3, spoken);
  check('the quiet voice lies under the send level and above silence', r.loudest < 0.006 && r.levels.activeSec >= 2, `${r.loudest} ${JSON.stringify(r.levels)}`);
  check('a closing window too quiet to be sent, with a voice in it, is reported', only(r.missing, UNSENT), JSON.stringify(r.missing));
  check('… and nothing is published for it', r.confirmed.length === 0, JSON.stringify(r.confirmed));
}
{
  const r = await call(speech(QUIET), 3, spoken, false);
  check('a quiet voice heard while no turn was open is reported', only(r.missing, UNSENT), JSON.stringify(r.missing));
}
{
  const r = await call(noise(0.004), 3, spoken, false);
  check('quiet noise heard while no turn was open reports nothing', r.missing.length === 0, JSON.stringify(r.missing));
}

console.log(`published ${createHash('sha256').update(JSON.stringify(published)).digest('hex')}`);
if (failed) { console.error(`\n❌ mixed voice-without-text: ${failed} check(s) failed`); process.exit(1); }
console.log('✅ mixed voice-without-text: voice with no text is reported, noise and normal calls are not');
