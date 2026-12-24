/**
 * A reply shorter than the least final window is sent once it holds a quarter second of voice, marked so
 * that only text with times and a good score is taken from its answer. A click, a hum or a breath of the
 * same length is not sent.
 *   npx tsx src/pipeline/tests/short-reply.test.ts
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
const SR = 16000, FRAME = 1600;
/** A vowel on a gliding pitch, with overtones. */
const voice = (sec: number, level = 0.05) => {
  let phase = 0;
  return Float32Array.from({ length: Math.round(sec * SR) }, (_, n) => {
    phase += (2 * Math.PI * 140 * (1 + 0.3 * (n / SR))) / SR;
    return level * (0.7 * Math.sin(phase) + 0.5 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase));
  });
};
const hum = (sec: number) => Float32Array.from({ length: Math.round(sec * SR) }, (_, n) => 0.05 * Math.sin((2 * Math.PI * 100 * n) / SR));
let seed = 7;
const breath = (sec: number) => Float32Array.from({ length: Math.round(sec * SR) }, () => { seed = (seed * 1103515245 + 12345) % 2147483648; return 0.05 * (seed / 1073741824 - 1); });
const padded = (pcm: Float32Array, sec: number) => { const a = new Float32Array(Math.round(sec * SR)); a.set(pcm.subarray(0, a.length)); return a; };

async function reply(pcm: Float32Array, o: { score?: number; text?: string; faults?: number; reconfirmSec?: number } = {}) {
  const marks: (boolean | undefined)[] = [], texts: string[] = [];
  let faults = o.faults ?? 0;
  const lane = createGmeetPipeline({
    transcribe: async (audio, _prompt, hint) => {
      marks.push(hint?.quietVoiceOnly);
      if (faults-- > 0) throw new Error('stt refused');
      const sec = audio.length / SR;
      return { text: o.text ?? 'Sure.', language: 'en', duration: sec, segments: [{ text: o.text ?? 'Sure.', start: 0, end: sec, avg_logprob: o.score }] } as never;
    },
    sink: { segment(s) { if (s.text.trim()) texts.push(s.text); }, draft() {}, finalize() {} },
    onError: () => {}, coverageLogIntervalMs: 0, reconfirmSec: o.reconfirmSec ?? 10,
    config: { submitInterval: 0.1, idleTimeoutSec: 0.3, finalRetryBaseMs: 50, finalRetryMaxMs: 50 },
  });
  for (let i = 0; i < pcm.length; i += FRAME) lane.feedAudio(0, 'Anna', pcm.slice(i, i + FRAME), 1_800_000_000_000 + (i / SR) * 1000);
  await new Promise((r) => setTimeout(r, 1000));
  await lane.dispose();
  return { marks, texts, coverage: lane.coverage() };
}

for (const reconfirmSec of [0, 10]) {
  const r = await reply(voice(0.6), { score: -0.3, reconfirmSec });
  check(`a 0.6 s reply is sent once, marked, and written (second pass ${reconfirmSec ? 'on' : 'off'})`, r.marks.length === 1 && r.marks[0] === true && r.texts.join() === 'Sure.', r);
  check('… and counts as transcribed', r.coverage.transcribedSec === 0.6 && r.coverage.shortSec === 0, r.coverage);
}
{
  const r = await reply(voice(0.6), { score: -0.3, text: 'Thank you.' });
  check('a phrase the service is known to invent is not written, whatever its score', r.marks.length === 1 && r.texts.length === 0, r);
}
for (const [name, score] of [['a poor score', -1.2], ['no score', undefined]] as const) {
  const r = await reply(voice(0.6), { score });
  check(`its answer with ${name} is not written`, r.marks.length === 1 && r.texts.length === 0, r);
}
{
  const r = await reply(voice(0.6), { score: -0.3, faults: 1 });
  check('a failed request for it is sent again, marked', r.marks.length === 2 && r.marks.every((m) => m === true) && r.texts.join() === 'Sure.', r);
}
for (const [name, pcm] of [['a hum', hum(0.6)], ['a breath', breath(0.6)], ['a tenth of a second of voice', padded(voice(0.1), 0.6)]] as const) {
  const r = await reply(pcm, { score: -0.3 });
  check(`${name} is not sent, and counts as short`, r.marks.length === 0 && r.texts.length === 0 && r.coverage.shortSec === 0.6, r);
}
{
  const r = await reply(voice(1.5), { score: -0.3, reconfirmSec: 0 });
  check('a reply of 1.5 s goes out as any other window, unmarked', r.marks.length === 1 && r.marks[0] === undefined && r.texts.join() === 'Sure.', r);
}

if (failed) { console.error(`\n❌ short-reply: ${failed} check(s) FAILED.`); process.exit(1); }
console.log('\n✅ short-reply: a short reply with a voice in it is sent, and written only on a good score');
