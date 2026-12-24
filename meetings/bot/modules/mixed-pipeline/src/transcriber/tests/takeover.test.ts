/**
 * A speaker takes over, on a platform whose hint is the server's own verdict on who speaks. Where the segmenter finds
 * no edge, both voices are in one turn. No word is lost or said twice, and each is under the name of the person who
 * said it, however late the hint comes.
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
/** Every line the lanes of this file log. */
const logged: string[] = [];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

const START = 1000;
const WORD_MS = 400;
/** The words said, one every 400 ms from 1.0 s on. */
const script = (count: number) => Array.from({ length: count }, (_, i) => `w${i}`);
/** In a pause the same samples, a hundred times quieter. */
const QUIET = 0.01;
const frameAt = (tMs: number, quiet: boolean) =>
  Float32Array.from({ length: 1600 }, (_, i) => (0.05 + (tMs + i / 16) * 1e-6) * (quiet ? QUIET : 1));
const timeOf = (sample: number) => (sample / (sample < 0.01 ? QUIET : 1) - 0.05) / 1e-6;

interface Call {
  /** How many words are said. */
  words: number;
  hints: { name: string; tMs: number; isEnd?: boolean }[];
  verdict?: boolean;
  wordTimes?: boolean;
  /** Of those, the ones nobody says: from this one up to that one there is a pause. */
  pause?: [number, number];
  /** Where the segmenter cuts: it hears the pause and closes the turn in it. */
  cut?: boolean;
  /** The pause was never captured, as the capture side skips silence. */
  skipped?: boolean;
  /** Speech-to-text has no answer once the turn is over: the draft is all there is. */
  mute?: boolean;
  /** Words to a segment. */
  perSegment?: number;
  /** The words as the service writes them in the text, where that is not how it writes them one by one. */
  written?: (word: string, i: number) => string;
  /** Let the lane's own clock run beside the audio, so that it confirms as the turn goes on. */
  live?: boolean;
  env?: Record<string, string>;
}

async function run({ words, pause = [0, 0], cut = false, skipped = false, mute = false, hints, verdict = true, wordTimes = true, perSegment = words, written = (w) => w, live = false, env = {} }: Call) {
  Object.assign(process.env, env);
  let emit!: (ev: BoundaryEvent) => void;
  const rows = new Map<string, { name: string; text: string; startMs: number; endMs: number }>();
  let renames = 0;
  let over = false;
  const lane = await ChunkedTranscriber.create({
    language: 'en',
    hintIsVerdict: verdict,
    transcribe: async (pcm) => {
      if (mute && over) return { text: '', language: 'en', language_probability: 0.99, duration: pcm.length / 16000, segments: [] } as any;
      const from = timeOf(pcm[0]);
      const to = timeOf(pcm[pcm.length - 1]) + 1 / 16;
      /** How far into the window the instant `tMs` lies: sound that was skipped takes no room in it. */
      const into = (tMs: number) => { let n = 0; while (n < pcm.length && timeOf(pcm[n]) < tMs - 1) n += 16; return n / 16000; };
      const heard = script(words).map((word, i) => ({ word, i, start: START + i * WORD_MS, end: START + (i + 1) * WORD_MS }))
        .filter((w) => (w.i < pause[0] || w.i >= pause[1]) && w.start >= from - 2 && w.end <= to + 2);
      const segments = [];
      for (let i = 0; i < heard.length;) {
        const until = heard.findIndex((w) => Math.floor(w.i / perSegment) > Math.floor(heard[i].i / perSegment));
        const part = heard.slice(i, until < 0 ? undefined : until);
        i += part.length;
        segments.push({
          text: part.map((w) => written(w.word, w.i)).join(' '), start: into(part[0].start), end: into(part.at(-1)!.end),
          ...(wordTimes ? { words: part.map((w) => ({ word: ` ${w.word}`, start: into(w.start), end: into(w.end) })) } : {}),
        });
      }
      return { text: segments.map((s) => s.text).join(' '), language: 'en', language_probability: 0.99, duration: pcm.length / 16000, segments } as any;
    },
    publish: (name, confirmed) => { for (const { segmentId, text, startMs, endMs } of confirmed) rows.set(segmentId, { name, text, startMs, endMs }); },
    publishPending() {}, clearPending() {},
    log: (line: string) => logged.push(line),
    rename: (_from, to, segments) => { renames++; for (const s of segments) rows.get(s.segmentId)!.name = to; },
    makeSegmenter: async (onBoundary): Promise<BoundarySource> => { emit = onBoundary; return { appendFrame: async () => {}, reset() {} }; },
  } as any);
  for (const name of Object.keys(env)) delete process.env[name];
  const end = START + words * WORD_MS;
  const due = [...hints];
  emit({ tMs: START, kind: 'silence→speaker', confidence: 0.9 });
  const [quietFrom, quietTo] = pause.map((word) => START + word * WORD_MS);
  for (let t = START; t < end; t += 100) {
    if (cut && t === quietFrom) emit({ tMs: t, kind: 'speaker→silence', confidence: 0.9 });
    if (cut && t === quietTo) emit({ tMs: t, kind: 'silence→speaker', confidence: 0.9 });
    while (due.length && due[0].tMs <= t) { const h = due.shift()!; lane.recordHint(h.name, 'dom-active', h.tMs, h.isEnd); }
    if (!(skipped && t >= quietFrom && t < quietTo)) lane.feedAudio(frameAt(t, t >= quietFrom && t < quietTo), t);
    if (live) await sleep(100);
  }
  over = true;
  emit({ tMs: end, kind: 'speaker→silence', confidence: 0.9 });
  await sleep(300);
  for (const h of due) lane.recordHint(h.name, 'dom-active', h.tMs, h.isEnd);
  await lane.dispose();
  const said = [...rows.values()].sort((a, b) => a.startMs - b.startMs);
  const of = (name: string) => said.filter((r) => r.name === name).map((r) => r.text).join(' ');
  return { said, of, all: said.map((r) => r.text).join(' '), renames, stats: lane.stats() };
}

/** `name` speaks from `from` to `to`: lit `late` ms after that, asserted again every 2 s, dark a second after the end. */
const lit = (name: string, from: number, to: number, late = 1000) => [
  ...Array.from({ length: Math.ceil((to + 1000 - from - late) / 2000) }, (_, i) => ({ name, tMs: from + late + i * 2000 })),
  { name, tMs: to + 1000, isEnd: true },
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
  const { said, of } = await run({ words: 20, hints: takeover, env: { VEXA_HINT_CUT_LAG_MS: '1850' } });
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
for (const late of [300, 700, 1100]) {
  // Anna says w0-w9, nobody speaks for 0.8 s, Boris says w12-w19. The end of Anna's light is Boris's hint
  const hints = [{ name: 'Anna', tMs: 2000 }, { name: 'Anna', tMs: 4000 }, { name: 'Anna', tMs: 5800 + late, isEnd: true }, { name: 'Boris', tMs: 5800 + late }];
  const missed = await run({ words: 20, pause: [10, 12], hints });
  check(`a hint ${late} ms late after a pause: each word is under who said it`,
    missed.of('Anna') === range(0, 10) && missed.of('Boris') === range(12, 20), missed.said);
  const cut = await run({ words: 15, pause: [10, 12], cut: true, hints });
  check(`… and so is a reply of three words in a turn of its own`,
    cut.of('Anna') === range(0, 10) && cut.of('Boris') === range(12, 15), cut.said);
}
{
  const hints = [...lit('Anna', 1000, 5000).slice(0, -1), { name: 'Anna', tMs: 6700, isEnd: true }, { name: 'Boris', tMs: 6700 }, { name: 'Boris', tMs: 8700 }];
  const gap = await run({ words: 20, pause: [10, 12], skipped: true, hints });
  check('silence that was never captured does not move the words after it to the speaker before',
    gap.of('Anna') === range(0, 10) && gap.of('Boris') === range(12, 20), gap.said);
  const draft = await run({ words: 20, pause: [10, 12], live: true, mute: true, hints });
  check('a draft that is all there is when the turn closes is split between its speakers too',
    draft.of('Anna') === range(0, 10) && draft.of('Boris').startsWith('w12') && !draft.all.includes('w10'), draft.said);
}
{
  // Anna to w9, a pause, Boris w12-w14, and Clara takes over from him without one, 0.9 s after his hint
  const { said, of } = await run({ words: 24, pause: [10, 12], hints: [
    { name: 'Anna', tMs: 2000 }, { name: 'Anna', tMs: 4000 }, { name: 'Anna', tMs: 6500, isEnd: true }, { name: 'Boris', tMs: 6500 },
    { name: 'Boris', tMs: 7400, isEnd: true }, { name: 'Clara', tMs: 7400 }, { name: 'Clara', tMs: 9400 },
  ] });
  check('a pause answers one hint only: the speaker between two hints keeps the words up to the second',
    of('Anna') === range(0, 10) && of('Clara').endsWith('w23') && !of('Clara').includes('w12') && !of('Clara').includes('w13'), said);
}
{
  const { of, all, said } = await run({ words: 20, pause: [10, 12], hints: lit('Anna', 1000, 9000) });
  check('a hint that never comes leaves the words under the name that is lit, and loses none',
    of('Anna') === all && all === `${range(0, 10)} ${range(12, 20)}`, said);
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
check('the log holds no name and none of the words', logged.length > 0 && !logged.some((l) => /Anna|Boris|\bw\d+\b/.test(l)),
  logged.find((l) => /Anna|Boris|\bw\d+\b/.test(l)));
console.log(failed ? `❌ takeover: ${failed} failed` : '✅ takeover: every word once, under its own speaker');
process.exit(failed ? 1 : 0);
