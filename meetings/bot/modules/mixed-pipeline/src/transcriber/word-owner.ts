/**
 * Who said each word, on the transport's timeline. A decoder's sentence can cross a change of speaker, and two
 * sources are rarely audible together for longer than a second: asking per word leaves a sliver unnamed where
 * asking per turn would leave a sentence.
 */

import type { TrackNamer } from '../naming/index.js';
import type { CsrcTurnSource } from '../turns/index.js';
import type { TimedText } from './output-gates.js';
import { PROVISIONAL_SPEAKER, type LaneSettings } from './settings.js';

/** A stretch of one segment said by one person. */
export interface OwnedText { name: string; text: string; startMs: number; endMs: number; language: string }

export class WordOwner {
  constructor(private readonly namer: TrackNamer, private readonly settings: LaneSettings) {}

  /** Cut `segment`, heard in the window that starts at `windowStart`, where its owner changes. */
  split(segment: TimedText, windowStart: number, turnName: string, transport: CsrcTurnSource | null): OwnedText[] {
    const whole = (name: string): OwnedText[] => [{ ...segment, name }];
    if (!transport) return whole(turnName);
    const words = segment.words?.filter((w) => typeof w.start === 'number' && (w.word ?? '').trim());
    // Without word times the segment is still a span, and the span has an owner.
    if (!words?.length) return whole(this.at((segment.startMs + segment.endMs) / 2, transport));

    const pieces: OwnedText[] = [];
    for (const word of words) {
      const startMs = windowStart + word.start * 1000;
      const endMs = windowStart + (word.end ?? word.start) * 1000;
      const name = this.at((startMs + endMs) / 2, transport);
      const last = pieces.at(-1);
      // Words are joined as they came: the decoder's own tokens carry the spaces, and a suffix has none.
      if (last?.name === name) {
        last.text += word.word;
        last.endMs = Math.max(last.endMs, endMs);
      } else {
        pieces.push({ name, text: word.word, startMs, endMs: Math.max(endMs, startMs + 1), language: segment.language });
      }
    }
    const first = pieces[0];
    const last = pieces[pieces.length - 1];
    first.startMs = Math.min(first.startMs, segment.startMs);
    last.endMs = Math.max(last.endMs, segment.endMs);
    return pieces.map((piece) => ({ ...piece, text: piece.text.trim() }));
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
