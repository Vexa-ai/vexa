/**
 * What a filter that leaves one person out is given, what it answers, and what the bot says of it.
 *
 * There are two, because the platforms hand over sound in two ways. Google Meet moves people between a few channels, so
 * each frame is judged by who is shown speaking around it (leave-one-out.ts). Zoom keeps one channel for each speaker, so
 * the question is whose channel it is (leave-one-out-tracks.ts). The gate knows only what stands here.
 */
import type { Frame } from './gate.js';

/** What the page showed at one moment. */
export interface Scan {
  tMs: number;
  /** Who is shown speaking, one entry for each tile, so two people with one name are two entries. Read now, and not
   *  smoothed over several reads. */
  lit: readonly string[];
  /** Tiles shown speaking whose name could not be read. */
  unnamed: number;
  /** The names of the tiles on the page, one entry for each, without the bot's own. On Google Meet all of them, speaking
   *  or not. On Zoom those outside the active-speaker one, which can be a second picture of somebody. */
  tiles: readonly string[];
}

/** Why a frame did not go on: nobody watched the page, whoever refused did not have exactly one tile on it, it is taken
 *  for the sound of somebody who refused, it was not clear who spoke, the channel was too quiet to be a voice, or it is
 *  not sure yet whose channel it is. */
export type Why = 'no_scans' | 'no_tile' | 'refused' | 'unclear' | 'quiet' | 'not_sure';

/** Seconds of sound since the first refusal, by what became of it. `dropped` has the reasons this filter knows.
 *  `undecided` is what was still held at the end. */
export interface LeftOutSeconds { passed: number; dropped: Partial<Record<Why, number>>; undecided: number }

export interface PersonFilter {
  /** A frame from before anybody is out, or one that does not go on anyway. Only when its channel had a voice is
   *  remembered, never the sound. */
  hears(frame: Frame): void;
  /** Keep this frame until it can be decided. */
  hold(frame: Frame): void;
  /** Told also while nobody is out, so that the first frames after a refusal can be judged. */
  scan(scan: Scan): void;
  /** The latest scan is fresh and shows one participant of this name: they can be told apart now. */
  sees(nameKey: string, nowMs: number): boolean;
  /** Time went on without a frame or a scan. For a filter that must not wait for the next one. */
  tick?(nowMs: number): void;
  /** The capture numbers its channels from the beginning again. For a filter that remembers whose a channel is. */
  restarted?(): void;
  /** Drop every frame still held. */
  forget(): void;
  seconds(): LeftOutSeconds;
  /** One log line with the counts that a measurement of this filter needs. No name and no text. */
  measured?(): string;
}

export interface PersonFilterOptions {
  /** Name keys of everybody who is left out. Read at every decision. */
  out: ReadonlySet<string>;
  /** A frame that may go on, under the name the page showed. */
  release: (frame: Frame) => void;
  dropped?: (why: Why) => void;
}

export type MakePersonFilter = (opts: PersonFilterOptions) => PersonFilter;

/** One spelling for one name. Empty for a name that names nobody. */
export function nameKey(name: string | undefined): string {
  const key = (name ?? '').normalize('NFC').replace(/\s+/g, ' ').trim().toLowerCase();
  return key === 'unknown' ? '' : key;
}

/** A channel counts as somebody's voice from this loudness (RMS) on. */
const AUDIBLE_RMS = 0.003;

export function loudness(pcm: Float32Array): number {
  let sum = 0;
  for (const v of pcm) sum += v * v;
  return pcm.length > 0 ? Math.sqrt(sum / pcm.length) : 0;
}

export const audible = (pcm: Float32Array): boolean => loudness(pcm) >= AUDIBLE_RMS;

/** What the bot says of dropped sound: one log line for each reason, without a name. Sound dropped while the page is
 *  watched is no fault, so `dealtWith` is called; without scans it is one, and the deaf-lane watch may report it. */
export function whenDropped(dealtWith: () => void): (why: Why) => void {
  const said = new Set<Why>();
  const texts: Record<Why, string> = {
    no_scans: 'the page is not watched, so nobody is transcribed',
    no_tile: 'the page does not show exactly one tile of that name, so nobody is transcribed',
    refused: 'as far as the page tells it is they who speak, so that sound is dropped',
    unclear: 'it is not clear who speaks, so that sound is dropped',
    quiet: 'a channel is too quiet to be a voice, so its sound is dropped',
    not_sure: 'it is not sure yet whose channel this is, so its sound is dropped',
  };
  return (why) => {
    if (!said.has(why)) { said.add(why); console.log(`[bot] a participant is left out: ${texts[why]}`); }
    if (why !== 'no_scans') dealtWith();
  };
}

/** What a meeting's end says of it, so that the speech lost to doubt can be measured. No name and no text. */
export function describeLeftOut({ passed, dropped, undecided }: LeftOutSeconds): string {
  const s = (n: number): string => `${n.toFixed(1)}s`;
  const why = Object.entries(dropped).map(([name, n]) => `${name}=${s(n)}`).join(' ');
  return `[bot] a participant was left out: since then passed=${s(passed)} ${why} undecided=${s(undecided)}`;
}
