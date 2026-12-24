/**
 * A speaker takes over without a pause, on a platform whose hint is the server's own verdict on who speaks. The
 * segmenter finds no edge there, so both voices are in one turn, and no word is lost or said twice.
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
}

async function run({ words, hints, verdict = true, wordTimes = true, perSegment = words, written = (w) => w, live = false }: Call) {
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
  const { said, all, stats } = await run({ words: 20, hints: takeover });
  check('no word is lost or said twice at the takeover', all === range(0, 20), said);
  check('the hint opens no turn', stats.turns === 1, stats.turns);
}
console.log(failed ? `❌ takeover: ${failed} failed` : '✅ takeover: every word once');
process.exit(failed ? 1 : 0);
