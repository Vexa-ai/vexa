/**
 * A speaker's pinned language follows them when the host asks for it (languageRecheckMs), and stays
 * put when it does not. The STT here behaves like Whisper: asked in a language it answers in it,
 * asked freely it reports the language spoken.
 */
import '../../../../../scripts/test-clock.mjs';
import { createGmeetPipeline } from '../../index.js';
import type { TranscriptSegment } from '../../contracts/transcript-v1.js';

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
  // A service that reports a language by its name takes only the code back.
  const { calls, out } = await run(['english', 'english', 'english', 'english'], undefined);
  check('a language reported by name is not sent back as the request\'s language', calls.length > 2 && calls.every((c) => c.hint === undefined), show(calls));
  check('a language reported by name is still the transcript\'s', out.length > 0 && out.every((s) => s.language === 'english'), JSON.stringify(out.slice(-2)));
}
for (const code of ['en-US', 'zh-Hant-TW', 'EN']) {
  const { calls } = await run([code, code, code, code], undefined);
  check(`a code goes back as the service reported it ("${code}")`, calls[calls.length - 1].hint === code, show(calls));
}
{
  const { calls, out } = await run(['en', 'en', 'en', 'tamil', 'tamil', 'tamil', 'tamil'], 1);
  check('a speaker who changes to a language reported by name loses the pin and gets no other',
    calls.some((c) => c.hint === 'en') && !calls.some((c) => c.hint === 'tamil') && calls[calls.length - 1].hint === undefined && out[out.length - 1]?.language === 'tamil', show(calls));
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
{
  // Windows of one stretch answered in reverse order: the late answer to the shorter one is the same audio.
  const waiting: { samples: number; answer: () => void }[] = [];
  const hints: string[] = [];
  const pipe = createGmeetPipeline({
    transcribe: (pcm, _p, hint) => new Promise((resolve) => {
      hints.push(hint?.language ?? 'free');
      const lang = hint?.language ?? (hints.length <= 2 ? 'en' : 'nl');
      const text = `${lang} three four ${hints.length}`;
      const answer = () => resolve({ text, language: lang, language_probability: 0.95, duration: pcm.length / SR, segments: [{ start: 0, end: pcm.length / SR, text }] });
      if (lang === 'en') answer(); else waiting.push({ samples: pcm.length, answer });
    }),
    sink: { segment: () => {}, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500, languageRecheckMs: 1,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 99, pipelineDrafts: true },
  });
  let ts = 1_800_000_000_000;
  for (let i = 0; i < 40 && waiting.length < 2; i++) { pipe.feedAudio(0, 'Anna', speech(), ts); ts += 250; await sleep(30); }
  const overlapped = waiting.length >= 2 && waiting[1].samples > waiting[0].samples;
  if (overlapped) {
    const say = console.log;
    let moved = false;
    console.log = (...a: unknown[]) => { if (String(a[0]).includes('language pin moved')) moved = true; say(...a); };
    waiting[1].answer(); await sleep(20);
    waiting[0].answer(); await sleep(20);
    console.log = say;
    check('answers of one stretch in reverse order do not move the pin', !moved, hints.join(' '));
  } else check('two windows of one stretch were in flight together', false, String(waiting.length));
  for (const w of waiting) w.answer();
  void pipe.dispose();
}

// A quiet voice while the pin is due for a test: every request for it is marked, its answer is judged,
// and it never moves the pin.
for (const [name, prob, answered] of [
  ['a sure answer in another language', 0.95, true],
  ['an unsure one, asked again with the pin', 0.4, true],
  ['answers without a score', 0.4, false],
] as const) {
  // Voiced syllables, four a second, on a gliding pitch.
  let phase = 0, at = 0;
  const voice = (rms: number) => Float32Array.from({ length: FRAME }, () => {
    const t = at++ / SR;
    phase += (2 * Math.PI * 140 * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    return rms * 2 * Math.max(0, Math.sin(2 * Math.PI * 4 * t)) * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  });
  const seen: { hint: string; quiet: boolean }[] = [];
  const texts: string[] = [];
  let spoken = 'en';
  const pipe = createGmeetPipeline({
    transcribe: async (pcm, _p, hint) => {
      seen.push({ hint: hint?.language ?? 'free', quiet: hint?.quietVoiceOnly === true });
      const language = hint?.language ?? spoken;
      const text = `${language} words of number ${seen.length}`;
      return { text, language, language_probability: hint?.language ? 1 : spoken === 'en' ? 0.95 : prob, duration: pcm.length / SR,
        segments: [{ start: 0, end: pcm.length / SR, text, ...(answered || !hint?.quietVoiceOnly ? { avg_logprob: -0.2 } : {}) }] };
    },
    sink: { segment: (s) => { texts.push(s.text); }, draft: () => {}, finalize: () => {} },
    coverageLogIntervalMs: 0, onsetGapMs: 500, languageRecheckMs: 1,
    config: { submitInterval: 0.05, minAudioDuration: 0.5, confirmThreshold: 1, idleTimeoutSec: 0.1, quietVoice: true },
  });
  let ts = 1_800_000_000_000;
  const turn = async (rms: number) => {
    for (let i = 0; i < 8; i++) { pipe.feedAudio(0, 'Anna', voice(rms), ts); ts += 250; await sleep(10); }
    await sleep(700); ts += 2000;
  };
  for (let i = 0; i < 3; i++) await turn(0.05);
  const before = seen.length, shown = texts.length;
  spoken = 'nl';
  for (let i = 0; i < 3; i++) await turn(0.006);
  const quiet = seen.slice(before), late = texts.slice(shown);
  spoken = 'en';
  await pipe.dispose();
  const detail = JSON.stringify({ quiet, late });
  check(`quiet voice, ${name}: every request is marked`, quiet.length >= 3 && quiet.every((c) => c.quiet), detail);
  check(`quiet voice, ${name}: the pin stays`, !quiet.some((c) => c.hint === 'nl') && (prob > 0.8 || quiet.some((c) => c.hint === 'en')), detail);
  check(`quiet voice, ${name}: ${answered ? 'its text is published' : 'nothing is published'}`,
    answered ? late.length > 0 && late.every((t) => t.startsWith(prob > 0.8 ? 'nl ' : 'en ')) : late.length === 0, detail);
}

console.log(failed === 0 ? '\n✅ language-recheck: all checks passed' : `\n❌ language-recheck: ${failed} check(s) failed`);
process.exit(failed === 0 ? 0 : 1);
