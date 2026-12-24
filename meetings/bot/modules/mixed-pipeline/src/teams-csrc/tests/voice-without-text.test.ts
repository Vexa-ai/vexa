/**
 * On the Teams lane, a turn in which a voice was heard, that was answered, and that got no text is reported as a
 * missing range with a reason of its own; noise and a normal call report none. One mixed stream, so no speaker is
 * claimed for such a stretch. The lane also says how loud the routed frames were and how much text was cut as over
 * silence. The last line prints a digest of everything published, to compare across versions.
 *   npx tsx src/teams-csrc/tests/voice-without-text.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { createHash } from 'node:crypto';
import { TeamsCsrcGmeetPipeline, type TeamsCsrcTranscriptSegment } from '../pipeline.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = ''): void => {
  console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : `  — ${detail}`}`);
  if (!cond) failed++;
};
const SR = 16000, FRAME = 4096;
const NO_TEXT = 'voice heard, no text kept', CUT = 'voice heard, its text cut as over silence';
let seed = 11;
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
/** A square wave whose every frame has exactly this RMS. */
const level = (rms: number) => (n: number): number => (n % 2 ? rms : -rms);

type Answer = (sec: number) => Record<string, unknown>;
const TEXT = 'good morning everyone';
const spoken: Answer = (sec) => ({ text: TEXT, language: 'en', duration: sec, segments: [{ text: TEXT, start: 0, end: sec }] });
const empty: Answer = (sec) => ({ text: '', language: 'en', duration: sec, segments: [] });
const cutOverSilence: Answer = (sec) => ({ text: '', language: 'en', duration: sec, segments: [], overSilence: [{ start: 0, end: sec }] });
const music: Answer = (sec) => ({ text: '[Music]', language: 'en', duration: sec, segments: [{ text: '[Music]', start: 0, end: sec }] });
const published: unknown[] = [];

/** One source speaks `signal` for `sec` seconds; every request is answered by `answer`. */
async function call(signal: (n: number) => number, sec: number, answer: Answer) {
  let now = 0;
  const segments: TeamsCsrcTranscriptSegment[] = [];
  const pipe = new TeamsCsrcGmeetPipeline({
    lookbackMs: 0, flickerHoldMs: 0, onsetGapMs: 1000,
    buffer: { scheduleSubmissions: false, now: () => now },
    onSegment: (s) => { segments.push(s); published.push([s.text, s.startMs, s.endMs, s.completed]); },
    transcribe: async (pcm) => answer(pcm.length / SR) as never,
  });
  pipe.recordTransportEvent({ csrc: 301, active: true, tMs: 0 });
  for (let n = 0; n < Math.round((sec * SR) / FRAME); n++) {
    const f = new Float32Array(FRAME);
    for (let k = 0; k < FRAME; k++) f[k] = signal(n * FRAME + k);
    now = (n * FRAME / SR) * 1000;
    pipe.feedMixedAudio(f, now);
  }
  now += 1000;
  await pipe.requestTranscription(301, true);
  await pipe.dispose();
  return { texts: segments.filter((s) => s.completed && s.text.trim()).map((s) => s.text), missing: pipe.missingRanges(), levels: (pipe as { audioLevels?: () => { activeSec: number; activeRmsP50: number; overSilenceSec: number } }).audioLevels?.()
    ?? { activeSec: 0, activeRmsP50: 0, overSilenceSec: -1 } };
}

{
  const r = await call(speech(0.05), 4, spoken);
  check('a normal call: its text is published and no stretch is reported', r.texts.length > 0 && r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const r = await call(speech(0.05), 4, empty);
  check('a voice answered with no text is reported once, with its own reason',
    r.missing.length === 1 && r.missing[0].reason === NO_TEXT && r.missing[0].endMs - r.missing[0].startMs >= 1000, JSON.stringify(r.missing));
  check('… and no speaker is claimed for it', r.missing.every((m) => m.speakerName === 'Speaker'), JSON.stringify(r.missing));
  check('… and nothing is published', r.texts.length === 0, JSON.stringify(r.texts));
}
{
  const r = await call(speech(0.05), 4, cutOverSilence);
  check('a voice whose text was cut as over silence is reported with that reason',
    r.missing.length === 1 && r.missing[0].reason === CUT, JSON.stringify(r.missing));
  check('… and its seconds are counted', r.levels.overSilenceSec >= 3, JSON.stringify(r.levels));
}
{
  const r = await call(noise(0.05), 4, empty);
  check('noise answered with no text reports nothing', r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const r = await call(speech(0.05), 4, music);
  check('an answer that only marks music reports nothing', r.missing.length === 0, JSON.stringify(r.missing));
}
{
  const r = await call(level(0.02), 3, spoken);
  check('the level of the routed frames is counted', Math.abs(r.levels.activeRmsP50 - 0.02) < 0.001 && r.levels.activeSec >= 2.5, JSON.stringify(r.levels));
  check('… with nothing cut as over silence', r.levels.overSilenceSec === 0, JSON.stringify(r.levels));
}

console.log(`published ${createHash('sha256').update(JSON.stringify(published)).digest('hex')}`);
if (failed) { console.error(`\n❌ teams voice-without-text: ${failed} check(s) failed`); process.exit(1); }
console.log('✅ teams voice-without-text: answered voice with no text is reported, noise and normal calls are not');
