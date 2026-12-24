/**
 * A speaker takes over without a pause, on a platform whose hint is the server's own verdict on who speaks. The
 * segmenter finds no edge there, so both voices are in one turn. No word is lost or said twice, and each is under
 * the name of the person who said it.
 *
 * The stub hears only words that lie whole inside the window it is sent, as speech-to-text loses a word cut in half.
 * The audio carries its own time in its samples, so the stub knows which words those are.
 */
import '../../../../../scripts/test-clock.mjs';
import { ChunkedTranscriber, type BoundarySource } from '../../index.js';
import type { BoundaryEvent } from '../../turns/index.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const START = 1000;
const WORD_MS = 400;
/** The words said, one every 400 ms from 1.0 s on. */
const script = (count: number) => Array.from({ length: count }, (_, i) => `w${i}`);
const frameAt = (tMs: number) => Float32Array.from({ length: 1600 }, (_, i) => 0.05 + (tMs + i / 16) * 1e-6);
const timeOf = (sample: number) => (sample - 0.05) / 1e-6;

interface Call {
  /** How many words are said. */
  words: number;
  hints: { name: string; tMs: number; isEnd?: boolean }[];
  verdict?: boolean;
  wordTimes?: boolean;
  /** Words to a segment. */
  perSegment?: number;
  /** The words as the service writes them in the text, where that is not how it writes them one by one. */
  written?: (word: string, i: number) => string;
  /** Let the lane's own clock run beside the audio, so that it confirms as the turn goes on. */
  live?: boolean;
  env?: Record<string, string>;
}

async function run({ words, hints, verdict = true, wordTimes = true, perSegment = words, written = (w) => w, live = false, env = {} }: Call) {
  Object.assign(process.env, env);
  let emit!: (ev: BoundaryEvent) => void;
  const rows = new Map<string, { name: string; text: string; startMs: number; endMs: number }>();
  let renames = 0;
  const lane = await ChunkedTranscriber.create({
    language: 'en',
    hintIsVerdict: verdict,
    transcribe: async (pcm) => {
      const from = timeOf(pcm[0]);
      const to = from + pcm.length / 16;
      const heard = script(words).map((word, i) => ({ word, i, start: START + i * WORD_MS, end: START + (i + 1) * WORD_MS }))
        .filter((w) => w.start >= from - 2 && w.end <= to + 2);
      const segments = [];
      for (let i = 0; i < heard.length;) {
        const until = heard.findIndex((w) => Math.floor(w.i / perSegment) > Math.floor(heard[i].i / perSegment));
        const part = heard.slice(i, until < 0 ? undefined : until);
        i += part.length;
        segments.push({
          text: part.map((w) => written(w.word, w.i)).join(' '), start: (part[0].start - from) / 1000, end: (part.at(-1)!.end - from) / 1000,
          ...(wordTimes ? { words: part.map((w) => ({ word: ` ${w.word}`, start: (w.start - from) / 1000, end: (w.end - from) / 1000 })) } : {}),
        });
      }
      return { text: segments.map((s) => s.text).join(' '), language: 'en', language_probability: 0.99, duration: pcm.length / 16000, segments } as any;
    },
    publish: (name, confirmed) => { for (const { segmentId, text, startMs, endMs } of confirmed) rows.set(segmentId, { name, text, startMs, endMs }); },
    publishPending() {}, clearPending() {},
    rename: (_from, to, segments) => { renames++; for (const s of segments) rows.get(s.segmentId)!.name = to; },
    makeSegmenter: async (onBoundary): Promise<BoundarySource> => { emit = onBoundary; return { appendFrame: async () => {}, reset() {} }; },
  } as any);
  for (const name of Object.keys(env)) delete process.env[name];
  const end = START + words * WORD_MS;
  const due = [...hints];
  emit({ tMs: START, kind: 'silence→speaker', confidence: 0.9 });
  for (let t = START; t < end; t += 100) {
    while (due.length && due[0].tMs <= t) { const h = due.shift()!; lane.recordHint(h.name, 'dom-active', h.tMs, h.isEnd); }
    lane.feedAudio(frameAt(t), t);
    if (live) await sleep(100);
  }
  emit({ tMs: end, kind: 'speaker→silence', confidence: 0.9 });
  await sleep(300);
  for (const h of due) lane.recordHint(h.name, 'dom-active', h.tMs, h.isEnd);
  await lane.dispose();
  const said = [...rows.values()].sort((a, b) => a.startMs - b.startMs);
  const of = (name: string) => said.filter((r) => r.name === name).map((r) => r.text).join(' ');
  return { said, of, all: said.map((r) => r.text).join(' '), renames, stats: lane.stats() };
}

/** `name` speaks from `from` to `to`: lit 250 ms late, asserted again every 2 s, dark 250 ms late. */
const lit = (name: string, from: number, to: number) => [
  ...Array.from({ length: Math.ceil((to - from) / 2000) }, (_, i) => ({ name, tMs: from + 250 + i * 2000 })),
  { name, tMs: to + 250, isEnd: true },
];
const range = (from: number, to: number) => script(to).slice(from).join(' ');

// Anna says w0-w9; Boris takes over at 5.15 s, 150 ms into what the mix has as w10.
const takeover = [...lit('Anna', 1000, 5150), ...lit('Boris', 5150, 9000)];
{
  const { said, of, all } = await run({ words: 20, hints: takeover });
  check('no word is lost or said twice at the takeover', all === range(0, 20), said);
  check('each word is under the name of who said it', of('Anna') === range(0, 10) && of('Boris') === range(10, 20), said);
  check('the two rows follow each other in time', said.length === 2 && said[0].endMs <= said[1].startMs, said);
}
{
  const { said, of, renames } = await run({ words: 20, hints: takeover, wordTimes: false });
  check('a segment without word times stays whole, under the turn\'s name', said.length === 1 && said[0].text === range(0, 20) && said[0].name !== 'Speaker', said);
  check('… and nothing is repainted', renames === 0 && of(said[0].name) === range(0, 20), renames);
}
{
  // Anna to w17; the hint moves to Boris over the last two words
  const { said, of } = await run({ words: 20, hints: [...lit('Anna', 1000, 8200), ...lit('Boris', 8200, 9000)] });
  check('two words at the edge keep the turn\'s name', of('Anna') === range(0, 20), said);
}
{
  const { said, of } = await run({ words: 20, hints: takeover, env: { VEXA_HINT_CUT_LAG_MS: '1100' } });
  check('a longer lag of the hint moves the split earlier', of('Anna') === range(0, 8) && of('Boris') === range(8, 20), said);
  const least = await run({ words: 20, hints: [...lit('Anna', 1000, 7000), ...lit('Boris', 7000, 9000)], env: { VEXA_HINT_CUT_MIN_TURN_MS: '3000' } });
  check('a stretch shorter than the least length keeps the turn\'s name', least.of('Anna') === range(0, 20), least.said);
}
{
  const { of, all, said } = await run({ words: 20, hints: takeover, written: (w, i) => (i % 5 === 4 ? `${w},` : w) });
  check('punctuation that is only in the text stays with its word',
    all === script(20).map((w, i) => (i % 5 === 4 ? `${w},` : w)).join(' ') && of('Anna').endsWith('w9,') && of('Boris').startsWith('w10'), said);
}
{
  const { said, all } = await run({ words: 20, hints: takeover, written: (w, i) => (i === 3 ? 'three' : w) });
  check('words that do not match the text leave it whole', said.length === 1 && all.includes('three') && all.split(' ').length === 20, said);
}
{
  // Anna 4 s, then Boris 16 s: the turn is Anna's when her words confirm, and Boris's by its end
  const hints = [...lit('Anna', 1000, 5150), ...lit('Boris', 5150, 21_000)];
  const { said, of, all, stats } = await run({ words: 50, hints, perSegment: 5, live: true });
  check('a turn that gets another name as it grows: every word once', all === range(0, 50), said);
  check('… and words known to be the first speaker\'s stay theirs', of('Anna') === range(0, 10) && of('Boris') === range(10, 50), said);
  check('… in one turn', stats.turns === 1, stats.turns);
}
{
  // Nobody is lit until the turn is over; then Boris is
  const { said, renames } = await run({ words: 5, hints: [{ name: 'Boris', tMs: 3250 }] });
  check('a name that comes after the turn closed still repaints it', renames === 1 && said.every((r) => r.name === 'Boris'), said);
}
{
  const { said, renames, stats } = await run({ words: 20, hints: takeover, verdict: false });
  check('where the hint is no verdict a segment stays whole', said.length === 1 && said[0].text === range(0, 20) && stats.hintSplits === 0 && renames === 0, said);
}
console.log(failed ? `❌ takeover: ${failed} failed` : '✅ takeover: every word once, under its own speaker');
process.exit(failed ? 1 : 0);
