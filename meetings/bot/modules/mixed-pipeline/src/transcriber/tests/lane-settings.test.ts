/**
 * The lane reads its settings when it starts: a value set after this module loaded still reaches it. Each check runs
 * the same scripted audio with today's value and with another one.
 *   npx tsx src/transcriber/tests/lane-settings.test.ts
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';

let failed = 0;
const check = (name: string, ok: boolean, detail = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${detail}`}`);
  if (!ok) failed++;
};
const settle = () => new Promise((r) => setTimeout(r, 50));
const LONG = 'one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen';

interface Turns { pauseMs?: number; probability?: number; text?: (window: number) => string; firstAt?: number }

/** Anna speaks from 1.0 s and Boris takes over at 5.0 s; after `pauseMs` one more turn follows. */
async function run(env: Record<string, string>, { pauseMs = 1000, probability = 0.99, text = () => LONG, firstAt = 1000 }: Turns = {}) {
  Object.assign(process.env, env);
  let emit!: (ev: BoundaryEvent) => void;
  const log: string[] = [], prompts: (string | undefined)[] = [], published: string[] = [];
  const lane = await ChunkedTranscriber.create({
    hintCutsTurns: true,
    transcribe: async (pcm, prompt) => {
      const end = pcm.length / 16000, said = text(prompts.push(prompt));
      return { text: said, language: 'en', language_probability: probability, duration: end, segments: [{ text: said, start: 0, end }] };
    },
    publish: (_speaker, confirmed) => { published.push(...confirmed.map((s) => s.text)); },
    publishPending() {}, clearPending() {}, rename() {},
    makeSegmenter: async (onBoundary): Promise<BoundarySource> => { emit = onBoundary; return { appendFrame: async () => {}, reset() {} }; },
    log: (line) => log.push(line),
  });
  for (const name of Object.keys(env)) delete process.env[name];
  const frame = new Float32Array(1600).fill(0.05);
  const feed = (from: number, to: number) => { for (let t = from; t < to; t += 100) lane.feedAudio(frame, t); };
  feed(0, firstAt);
  emit({ tMs: firstAt, kind: 'silence→speaker', confidence: 0.9 });
  feed(firstAt, firstAt + 4250);
  lane.recordHint('Anna', 'dom-active', firstAt);
  lane.recordHint('Boris', 'dom-active', firstAt + 4250);
  await settle();
  const end = firstAt + 8000, again = end + pauseMs;
  feed(firstAt + 4250, end);
  emit({ tMs: end, kind: 'speaker→silence', confidence: 0.9 });
  await settle();
  emit({ tMs: again, kind: 'silence→speaker', confidence: 0.9 });
  feed(again, again + 3000);
  emit({ tMs: again + 3000, kind: 'speaker→silence', confidence: 0.9 });
  await settle();
  await lane.dispose();
  const cut = log.map((l) => /hint cut: .* at (\d+)/.exec(l)?.[1]).find(Boolean);
  return { cut: Number(cut), extended: log.some((l) => l.includes('back-extended')), prompts, published, last: prompts.at(-1) };
}

{
  const [today, set] = [await run({}), await run({ VEXA_HINT_CUT_LAG_MS: '1000' })];
  check('a hint cuts 250 ms before it arrived; 1000 when set so', today.cut === 5000 && set.cut === 4250, `${today.cut} ${set.cut}`);
  const young = await run({ VEXA_HINT_CUT_MIN_TURN_MS: '9000' });
  check('a turn younger than the least age is not cut', Number.isNaN(young.cut), String(young.cut));
}
{
  const [today, set] = [await run({}, { firstAt: 5000 }), await run({ VEXA_FIRST_TURN_REACH_MS: '2000' }, { firstAt: 5000 })];
  check('the first turn reaches 5 s back to the first audio; not when only 2 s are allowed', today.extended && !set.extended);
}
{
  const text = (n: number) => `${n} ${LONG} ${LONG} ${LONG}`;
  const [today, set] = [await run({}, { text }), await run({ VEXA_PROMPT_TAIL_CHARS: '40' }, { text })];
  check('the prompt is 200 characters; 40 when set so', today.last?.length === 200 && set.last?.length === 40, `${today.last?.length} ${set.last?.length}`);
}
{
  const [today, set] = [await run({}, { pauseMs: 4000 }), await run({ VEXA_SILENCE_PROMPT_RESET_MS: '5000' }, { pauseMs: 4000 })];
  check('a pause of 4 s clears the prompt; not when 5 s are asked for', today.last === undefined && !!set.last, `${today.last} ${set.last}`);
}
{
  const [today, set] = [await run({}, { probability: 0.4 }), await run({ VEXA_MIN_LANGUAGE_PROBABILITY: '0.5' }, { probability: 0.4 })];
  check('an answer 40% sure of its language is published; not when 50% are asked for', today.published.length > 0 && set.published.length === 0);
}
console.log(failed ? `❌ ${failed} failed` : '✅ lane settings reach the lane at its start');
process.exit(failed ? 1 : 0);
