/**
 * What a second recognition did not read, and reading it.
 *
 * The speech service can stop after the first sentence of the audio it is sent, or skip one, and still answer well
 * formed text. When the answer leaves out words that were already shown, its own times say which of the two it is:
 * a stretch with a voice in it and no word of the answer was not read, and is sent again by itself. With no such
 * stretch the words shown were a first, worse hearing of what the answer holds.
 */
import type { TranscriptionResult, TranscriptionSegment } from '@vexa/transcribe-whisper';
import { lostWords } from './lost-words.js';

const SR = 16_000;
/** A stretch without a word is looked at from this length on (s): pauses inside a sentence are shorter. */
const UNREAD_SEC = 1;
/** … and counts as unread when at least this much of it (s) is as loud as speech. */
const VOICE_SEC = 0.5;
/** The longest a word is taken to last (s): over speech it skipped, the service stretches the word beside it. */
const WORD_SEC = 1;
/** An answer is read on at most so many times. */
const MAX_READS = 3;
/** Loudness is judged by steps of this many samples. */
const STEP = 480;

type Span = { from: number; to: number };
type Part = Pick<TranscriptionSegment, 'start' | 'end' | 'text' | 'words'>;

const clean = (text: string) => text.replace(/\s+/g, ' ').trim();
const textOf = (parts: Part[]) => clean(parts.map((p) => p.text.trim()).join(' '));

function loudness(pcm: Float32Array): number[] {
  const out: number[] = [];
  for (let i = 0; i + STEP <= pcm.length; i += STEP) {
    let sum = 0;
    for (let k = i; k < i + STEP; k++) sum += pcm[k] * pcm[k];
    out.push(Math.sqrt(sum / STEP));
  }
  return out;
}

/** The longest stretch of the audio that holds a voice and no word of the answer. */
function unread(parts: Part[], loud: number[], sec: number): Span | undefined {
  const words = parts.flatMap((p) => p.words?.length
    ? p.words.map((w) => ({ from: w.start, to: Math.min(w.end, w.start + WORD_SEC) })) : [{ from: p.start, to: p.end }]);
  // Speech is at least a quarter as loud as the louder tenth of this audio.
  const bar = Math.max(0.0025, ([...loud].sort((a, b) => a - b)[Math.floor(loud.length * 0.9)] ?? 0) / 4);
  let longest: Span | undefined, read = 0;
  for (const next of [...words.sort((a, b) => a.from - b.from), { from: sec, to: sec }]) {
    if (next.from - read >= UNREAD_SEC && next.from - read > (longest ? longest.to - longest.from : 0)) {
      const steps = loud.slice(Math.ceil((read * SR) / STEP), Math.floor((next.from * SR) / STEP));
      if ((steps.filter((v) => v >= bar).length * STEP) / SR >= VOICE_SEC) longest = { from: read, to: next.from };
    }
    read = Math.max(read, next.to);
  }
  return longest;
}

/** The parts before and after a time, a segment that runs over it divided between its words. */
function divide(parts: Part[], at: number): [Part[], Part[]] {
  const before: Part[] = [], after: Part[] = [];
  for (const p of parts) {
    const n = p.words?.filter((w) => w.start < at).length ?? 0;
    if (p.start >= at) after.push(p);
    else if (!p.words?.length || n === p.words.length) before.push(p);
    else for (const [side, words] of [[before, p.words.slice(0, n)], [after, p.words.slice(n)]] as const) {
      if (words.length) side.push({ start: words[0].start, end: words[words.length - 1].end, text: words.map((w) => w.word).join(''), words });
    }
  }
  return [before, after];
}

/**
 * The answer to `pcm`, completed where it left out at least `minWords` words of `shown`.
 * `ask` sends one more request; undefined when it may not or heard nothing. `lost` is set when words are
 * still missing: the answer is then not to be used.
 */
export async function readOn(
  pcm: Float32Array, answer: TranscriptionResult, shown: string, minWords: number, prompt: string | undefined,
  ask: (pcm: Float32Array, prompt: string | undefined) => Promise<TranscriptionResult | undefined>,
): Promise<{ text: string; reads: number; lost?: string }> {
  let text = clean(answer.text ?? ''), reads = 0;
  let lost = lostWords(shown, text, minWords);
  if (!lost || !answer.segments?.length) return { text, reads, lost };
  // The earlier text said again in place of what was said now is no reading of this audio.
  const again = !!prompt && prompt.length >= text.length && clean(prompt).toLowerCase().endsWith(text.toLowerCase());
  let parts: Part[] = again ? [] : answer.segments;
  const sec = pcm.length / SR, loud = loudness(pcm);
  let gap = unread(parts, loud, sec);
  while (lost && gap && reads < MAX_READS) {
    const [before, after] = divide(parts, gap.from);
    reads++;
    const more = await ask(pcm.subarray(Math.floor(gap.from * SR), Math.ceil(gap.to * SR)), textOf(before).slice(-200) || undefined);
    if (!more?.segments?.length || !clean(more.text ?? '')) break;
    const from = gap.from;
    parts = [...before, ...more.segments.map((p) => ({ ...p, start: p.start + from, end: p.end + from,
      words: p.words?.map((w) => ({ ...w, start: w.start + from, end: w.end + from })) })), ...after];
    text = textOf(parts);
    lost = lostWords(shown, text, minWords);
    gap = unread(parts, loud, sec);
  }
  // Only the times of single words show that every stretch was read.
  if (lost && !gap && parts.length > 0 && parts.every((p) => p.words?.length)) lost = undefined;
  return { text, reads, lost };
}
