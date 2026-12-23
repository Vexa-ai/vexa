/**
 * A speaker's pinned language follows them when the host asks for it (languageRecheckMs), and stays
 * put when it does not. The STT here behaves like Whisper: asked in a language it answers in it,
 * asked freely it reports the language spoken.
 */
import { createGmeetPipeline } from './index.js';
import type { TranscriptSegment } from './contracts/transcript-v1.js';

const SR = 16000;
const FRAME = 4000;                                  // 250 ms
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name: string, ok: boolean, detail = '') => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};
const speech = () => Float32Array.from({ length: FRAME }, (_, i) => 0.2 * Math.sin(i / 7) * (1 + 0.5 * Math.sin(i / 900)));

type Call = { hint?: string; spoken: string; text: string };
/** Speaks `turns` (one language each) on one channel, a pause after each. */
async function run(turns: string[], recheckMs: number | undefined, prob = 0.95, turnFrames = 8) {
  const calls: Call[] = [];
  const out: TranscriptSegment[] = [];
  let spoken = turns[0];
  let n = 0;
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _prompt, hint) => {
      const language = hint?.language ?? spoken;
      const text = `${language} words of number ${++n}`;
      calls.push({ hint: hint?.language, spoken, text });
      return { text, language, language_probability: hint ? 1 : prob, duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] };
    },
    sink: { segment: (s) => { out.push(s); }, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1 },
    ...(recheckMs === undefined ? {} : { languageRecheckMs: recheckMs }),
  });
  let ts = 1_800_000_000_000;
  for (const lang of turns) {
    spoken = lang;
    for (let i = 0; i < turnFrames; i++) { pipe.feedAudio(0, 'Anna', speech(), ts); ts += 250; await sleep(10); }
    await sleep(120);
    ts += 2000;
  }
  await pipe.dispose();
  return { calls, out };
}
const show = (c: Call[]) => JSON.stringify(c.map((x) => `${x.spoken}<${x.hint ?? 'free'}`));

const turns = ['en', 'en', 'en', 'nl', 'nl', 'nl', 'nl', 'nl'];
{
  const { calls } = await run(turns, undefined);
  const dutch = calls.filter((c) => c.spoken === 'nl');
  check('off by default: the first language stays pinned', dutch.length > 0 && dutch.every((c) => c.hint === 'en'), show(calls));
}
{
  const { calls, out } = await run(turns, 1);
  const last = calls[calls.length - 1];
  check('on: the pin moves to the language now spoken', calls.some((c) => c.hint === 'nl'), show(calls));
  check('on: the transcript ends in it', last.spoken === 'nl' && last.text.startsWith('nl') && out[out.length - 1]?.language === 'nl', JSON.stringify(out.slice(-2)));
}
{
  const { calls } = await run(turns, 60_000);
  check('nothing is tested before the interval has passed', calls.filter((c) => c.spoken === 'nl').every((c) => c.hint === 'en'), show(calls));
}
{
  // One stretch of another language, then back: the window sent again as it grows counts once.
  const { calls } = await run(['en', 'en', 'en', 'nl', 'en', 'en'], 1, 0.95, 5);
  check('one stretch in another language does not move the pin', !calls.some((c) => c.hint === 'nl'), show(calls));
}
{
  let free = 0;
  const seen: string[] = [];
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _p, hint) => {
      seen.push(hint?.language ?? 'free');
      // Sure until pinned, then unsure guesses in another language whenever asked freely.
      const lang = hint?.language ?? (++free <= 2 ? 'en' : 'is');
      const text = `${lang} three four ${seen.length}`;
      return { text, language: lang, language_probability: lang === 'is' ? 0.4 : 0.95, duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] };
    },
    sink: { segment: (s) => { texts.push(s.text); }, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500, languageRecheckMs: 1,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1 },
  });
  const texts: string[] = [];
  let ts = 1_800_000_000_000;
  for (let t = 0; t < 5; t++) {
    for (let i = 0; i < 8; i++) { pipe.feedAudio(0, 'Anna', speech(), ts); ts += 250; await sleep(10); }
    await sleep(120); ts += 2000;
  }
  await pipe.dispose();
  check('an unsure detection is asked again with the pin and never shown',
    free > 2 && texts.length > 0 && !texts.some((x) => x.startsWith('is ')) && !seen.includes('is'), JSON.stringify({ seen, texts }));
}

console.log(failed === 0 ? '\n✅ language-recheck: all checks passed' : `\n❌ language-recheck: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
