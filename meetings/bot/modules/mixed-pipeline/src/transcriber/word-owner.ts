/**
 * Who said each word. A decoder's sentence can cross a change of speaker, so a segment is cut between its words where
 * their owner changes. Who that is comes from one of two timelines:
 *
 *   the transport   who was audible. Two sources are rarely audible together for longer than a second: asking per
 *                   word leaves a sliver unnamed where asking per turn would leave a sentence.
 *   the hints       who the platform showed as speaking, where its hint is the server's own verdict. They arrive
 *                   behind the speech, by a lag that varies, so a word or two are not enough to go against the
 *                   turn's name.
 *
 * With neither, a segment keeps the turn's name.
 */

import type { TranscriptionWord } from '@vexa/transcribe-whisper';
import type { TrackNamer } from '../naming/index.js';
import type { CsrcTurnSource } from '../turns/index.js';
import type { TimedText } from './output-gates.js';
import { isRealName } from './published.js';
import { PROVISIONAL_SPEAKER, type LaneSettings } from './settings.js';

/** Fewest words the hints may take from the turn's name. */
const HINT_MIN_WORDS = 3;

/** A stretch of one segment said by one person. */
export interface OwnedText { name: string; text: string; startMs: number; endMs: number; language: string }

/** One word, or several of one name joined, in audio time. */
interface Said { name: string; text: string; startMs: number; endMs: number; words: number }

export class WordOwner {
  /** Segments the hints cut. */
  hintSplits = 0;

  constructor(
    private readonly namer: TrackNamer,
    private readonly settings: LaneSettings,
    /** Who the platform showed as speaking `ms` into the window that starts at `windowStart`, or null; null for a
     *  platform whose hint is no verdict. */
    private readonly shownAt: ((windowStart: number, ms: number) => string | null) | null,
  ) {}

  /** Cut `segment`, heard in the window that starts at `windowStart`, where its owner changes. */
  split(segment: TimedText, windowStart: number, turnName: string, transport: CsrcTurnSource | null): OwnedText[] {
    const whole = (name: string): OwnedText[] => [{ ...segment, name }];
    if (!transport && !this.shownAt) return whole(turnName);
    const words = segment.words?.filter((w) => typeof w.start === 'number' && (w.word ?? '').trim()) ?? [];
    const timed = (text: string[], ownerAt: (tMs: number) => string): Said[] => words.map((word, i) => {
      const startMs = windowStart + word.start * 1000;
      const endMs = windowStart + (word.end ?? word.start) * 1000;
      return { name: ownerAt((startMs + endMs) / 2), text: text[i], startMs, endMs, words: 1 };
    });
    if (transport) {
      // Without word times the segment is still a span, and the span has an owner.
      if (!words.length) return whole(this.at((segment.startMs + segment.endMs) / 2, transport));
      return this.within(segment, joined(timed(words.map((w) => w.word), (tMs) => this.at(tMs, transport))));
    }
    const text = textPerWord(segment.text, words);
    if (!text) return whole(turnName);
    const shown = joined(timed(text, (tMs) => this.shownAt!(windowStart, tMs - windowStart) ?? turnName));
    const pieces = joined(shown.map((piece) => (this.mayTake(piece, turnName) ? piece : { ...piece, name: turnName })));
    if (pieces.length === 1) return whole(pieces[0].name);
    this.hintSplits++;
    return this.within(segment, pieces);
  }

  /** The pieces of `segment`, covering all of its time. */
  private within(segment: TimedText, pieces: Said[]): OwnedText[] {
    const first = pieces[0];
    const last = pieces[pieces.length - 1];
    first.startMs = Math.min(first.startMs, segment.startMs);
    last.endMs = Math.max(last.endMs, segment.endMs);
    return pieces.map(({ name, text, startMs, endMs }) => ({ name, text: text.trim(), startMs, endMs, language: segment.language }));
  }

  /** Is `piece` long enough for the hints to name it against the turn's own name? A turn without a name has none
   *  to keep. */
  private mayTake(piece: Said, turnName: string): boolean {
    return !isRealName(turnName)
      || (piece.words >= HINT_MIN_WORDS && piece.endMs - piece.startMs >= this.settings.hintCutMinTurnMs);
  }

  private at(tMs: number, transport: CsrcTurnSource): string {
    const { trackId, contested } = transport.ownerAt(tMs);
    const track = trackId ?? (contested ? this.byTiles(tMs, transport.tracksAudibleAt(tMs)) : undefined);
    return track ? this.namer.labelFor(track) : PROVISIONAL_SPEAKER;
  }

  /**
   * Which of two audible tracks speaks, by the tiles. The transport may hold a silent source open, and a lit
   * tile stays lit through silence, so what counts is which tile was asserted again around this instant. Tiles
   * decide only when every audible person has been shown by them before: a tile that never lights for someone
   * says nothing about their silence.
   */
  private byTiles(tMs: number, audible: string[]): string | undefined {
    const shown = audible.every((track) => {
      const name = this.namer.nameFor(track);
      return name !== null && this.namer.hintEvidenceFor(name) >= this.settings.contestedMinTileEvidence;
    });
    if (!shown) return undefined;
    const lit = this.namer.hintLeaderAt(tMs, this.settings.contestedHintToleranceMs) ?? this.namer.litNameAt(tMs);
    return lit ? audible.find((track) => this.namer.nameFor(track) === this.namer.canonicalCase(lit)) : undefined;
  }
}

/** Neighbours of one name as one piece. Their texts are joined as they came: they carry their own spaces. */
function joined(said: Said[]): Said[] {
  const pieces: Said[] = [];
  for (const next of said) {
    const last = pieces.at(-1);
    if (last?.name === next.name) {
      last.text += next.text;
      last.endMs = Math.max(last.endMs, next.endMs);
      last.words += next.words;
    } else {
      pieces.push({ ...next, endMs: Math.max(next.endMs, next.startMs + 1) });
    }
  }
  return pieces;
}

/** `text` cut before each of `words`, so that the parts joined are `text` again. Null when they do not follow each
 *  other in it with only spaces and punctuation between: a word would then be lost or said twice. */
function textPerWord(text: string, words: TranscriptionWord[]): string[] | null {
  const starts: number[] = [];
  let end = 0;
  const onlyMarks = (from: number, to: number): boolean => !/[\p{L}\p{N}]/u.test(text.slice(from, to));
  for (const { word } of words) {
    const at = text.indexOf(word.trim(), end);
    if (at < 0 || !onlyMarks(end, at)) return null;
    starts.push(at);
    end = at + word.trim().length;
  }
  if (!starts.length || !onlyMarks(end, text.length)) return null;
  starts[0] = 0;
  return starts.map((at, i) => text.slice(at, starts[i + 1]));
}
